from __future__ import annotations

import json
import shutil
import tempfile
import uuid
from pathlib import Path
from typing import Literal, Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from ...application.dto import (
    BatchCreateCommand,
    CreateJobCommand,
    RepackJobCommand,
    SendJobCommand,
    SetCustomCoverCommand,
)
from ...application.job_service import MangaJobApplicationService
from ...domain.exceptions import (
    DomainValidationError,
    EntityNotFoundError,
    InvalidJobStateError,
    MailDeliveryError,
)
from ...domain.ports.config_repository import ConfigRepository
from ...domain.value_objects import ProcessOptions, SmtpConfigUpdate
from ...infrastructure.paths import WEB_DIR
from ...infrastructure.system.desktop_adapter import (
    open_external_url,
    open_path_in_explorer,
    reveal_file_in_explorer,
    run_native_dialog,
)
from ..container import AppContainer
from .schemas import FromPathsRequest, RepackRequest, SendJobRequest


def create_app(
    config_store: Optional[ConfigRepository] = None,
    job_manager: Optional[MangaJobApplicationService] = None,
    container: Optional[AppContainer] = None,
) -> FastAPI:
    ctx = container or AppContainer.build(config_repo=config_store, job_service=job_manager)
    job_svc = ctx.job_service
    delivery_svc = ctx.delivery_service
    system_svc = ctx.system_service

    app = FastAPI(title="KindleHelper", version="2.0.0")
    app.state.container = ctx
    app.state.config_store = ctx.config_repo
    app.state.job_manager = job_svc
    app.state.dialog_provider = None

    if WEB_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")

    @app.get("/", response_class=HTMLResponse)
    def index() -> HTMLResponse:
        index_file = WEB_DIR / "index.html"
        if not index_file.exists():
            return HTMLResponse("<h1>KindleHelper UI 未找到</h1>", status_code=404)
        return HTMLResponse(index_file.read_text(encoding="utf-8"))

    @app.get("/api/meta")
    def get_meta():
        return system_svc.get_meta()

    @app.get("/api/preflight")
    def get_preflight(check_network: bool = True):
        return system_svc.run_preflight(check_network=check_network)

    @app.post("/api/open-external-url")
    def api_open_external_url(payload: dict):
        url = str(payload.get("url", "")).strip()
        if not (url.startswith("https://") or url.startswith("http://")):
            raise HTTPException(status_code=400, detail="仅允许打开 http/https 链接")
        open_external_url(url)
        return {"ok": True}

    @app.get("/api/config/smtp")
    def get_smtp_config():
        return delivery_svc.get_smtp_config()

    @app.put("/api/config/smtp")
    def update_smtp_config(payload: SmtpConfigUpdate):
        return delivery_svc.update_smtp_config(payload)

    @app.post("/api/config/smtp/test")
    def api_test_smtp():
        try:
            msg = delivery_svc.test_smtp_login()
            return {"ok": True, "message": msg}
        except MailDeliveryError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.post("/api/config/smtp/test-delivery")
    def api_test_delivery():
        try:
            msg = delivery_svc.send_connectivity_test_book()
            return {"ok": True, "message": msg}
        except MailDeliveryError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.put("/api/config/options")
    def update_default_options(options: ProcessOptions):
        return delivery_svc.update_default_options(options)

    @app.post("/api/dialog/pick-files")
    def pick_local_files():
        paths = run_native_dialog("files", dialog_provider=app.state.dialog_provider)
        return {"paths": paths}

    @app.post("/api/dialog/pick-folder")
    def pick_local_folder():
        paths = run_native_dialog("folder", dialog_provider=app.state.dialog_provider)
        return {"paths": paths}

    @app.post("/api/open-output-root")
    def open_output_root():
        open_path_in_explorer(job_svc.output_dir)
        return {"ok": True, "path": str(job_svc.output_dir)}

    @app.post("/api/open-sendtokindle")
    def open_send_to_kindle_web():
        open_external_url("https://www.amazon.com/sendtokindle")
        return {"ok": True}

    @app.get("/api/jobs")
    def list_jobs():
        return {"jobs": [j.model_dump() for j in job_svc.list_jobs()]}

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str):
        job = job_svc.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="任务不存在")
        return job

    @app.post("/api/jobs/from-paths")
    def create_jobs_from_paths(req: FromPathsRequest):
        valid_paths = [Path(p) for p in req.paths if p and Path(p).exists()]
        if not valid_paths:
            raise HTTPException(status_code=400, detail="未找到有效的本地文件或文件夹路径")
        created = job_svc.create_batch_from_paths(
            BatchCreateCommand(
                paths=valid_paths,
                book_title=req.book_title,
                author=req.author,
                batch_mode=req.batch_mode,
                options=req.options,
            )
        )
        return {"jobs": [j.model_dump() for j in created]}

    @app.post("/api/jobs/upload")
    async def upload_and_create_jobs(
        files: list[UploadFile] = File(...),
        book_title: str = Form(default=""),
        author: str = Form(default="KindleHelper"),
        batch_mode: Literal["separate", "merge"] = Form(default="merge"),
        options_json: str = Form(default="{}"),
    ):
        if not files:
            raise HTTPException(status_code=400, detail="请至少拖入或选择一个文件")

        try:
            opts = ProcessOptions(**json.loads(options_json)) if options_json else delivery_svc.get_default_options()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"处理参数格式错误: {exc}")

        delivery_svc.update_default_options(opts)
        upload_root = Path(tempfile.mkdtemp(prefix=f"kh_up_{uuid.uuid4().hex[:6]}_"))
        saved_paths: list[Path] = []
        try:
            for idx, up in enumerate(files):
                raw_name = (up.filename or f"file_{idx}").replace("\\", "/")
                parts = [p for p in raw_name.split("/") if p not in ("", ".", "..")]
                if not parts:
                    parts = [f"file_{idx}"]
                dest = upload_root.joinpath(*parts)
                dest.parent.mkdir(parents=True, exist_ok=True)
                with dest.open("wb") as out:
                    while True:
                        chunk = await up.read(1024 * 1024)
                        if not chunk:
                            break
                        out.write(chunk)
                saved_paths.append(dest)
        except Exception:
            shutil.rmtree(upload_root, ignore_errors=True)
            raise

        created = []
        if batch_mode == "separate" and len(saved_paths) > 1:
            loose_images: list[Path] = []
            standalone_items: list[Path] = []
            for p in saved_paths:
                if ctx.ingestor.detect_file_type(p) == "image":
                    loose_images.append(p)
                else:
                    standalone_items.append(p)

            for item in standalone_items:
                item_dir = Path(tempfile.mkdtemp(prefix="kh_item_"))
                moved = item_dir / item.name
                shutil.move(str(item), str(moved))
                created.append(
                    job_svc.create_job_from_command(
                        CreateJobCommand(
                            input_paths=[moved],
                            book_title=None,
                            author=author,
                            options=opts,
                            cleanup_upload_dir=item_dir,
                        )
                    )
                )
            if loose_images:
                created.append(
                    job_svc.create_job_from_command(
                        CreateJobCommand(
                            input_paths=loose_images,
                            book_title=book_title or None,
                            author=author,
                            options=opts,
                            cleanup_upload_dir=upload_root,
                        )
                    )
                )
            else:
                shutil.rmtree(upload_root, ignore_errors=True)
        else:
            inferred_title = book_title.strip() or None
            top_children = list(upload_root.iterdir())
            if not inferred_title and len(top_children) == 1 and top_children[0].is_dir():
                inferred_title = top_children[0].name
            created.append(
                job_svc.create_job_from_command(
                    CreateJobCommand(
                        input_paths=[upload_root] if (len(top_children) == 1 and top_children[0].is_dir()) else saved_paths,
                        book_title=inferred_title,
                        author=author,
                        options=opts,
                        cleanup_upload_dir=upload_root,
                    )
                )
            )

        return {"jobs": [j.model_dump() for j in created]}

    @app.get("/api/jobs/{job_id}/pages/{filename}")
    def get_job_page_image(job_id: str, filename: str):
        safe_name = Path(filename).name
        img_path = job_svc.pages_dir(job_id) / safe_name
        if not img_path.is_file():
            raise HTTPException(status_code=404, detail="页面图片不存在")
        return FileResponse(img_path, media_type="image/jpeg")

    @app.post("/api/jobs/{job_id}/repack")
    def repack_job(job_id: str, req: RepackRequest):
        try:
            return job_svc.repack_from_command(
                RepackJobCommand(
                    job_id=job_id,
                    included_page_ids=req.included_page_ids,
                    book_title=req.book_title,
                    reading_direction=req.reading_direction,
                    max_volume_mb=req.max_volume_mb,
                    output_format=req.output_format,
                    split_mode=req.split_mode,
                    cover_page_id=req.cover_page_id,
                )
            )
        except EntityNotFoundError:
            raise HTTPException(status_code=404, detail="任务不存在")
        except (DomainValidationError, InvalidJobStateError, ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.post("/api/jobs/{job_id}/cover")
    async def upload_job_cover(job_id: str, file: UploadFile = File(...)):
        tmp_dir = Path(tempfile.mkdtemp(prefix="kh_cov_"))
        try:
            raw_name = Path(file.filename or "cover.jpg").name
            dest = tmp_dir / raw_name
            with dest.open("wb") as out:
                while True:
                    chunk = await file.read(1024 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)
            return job_svc.set_custom_cover_from_command(
                SetCustomCoverCommand(job_id=job_id, image_path=dest, source_name=raw_name)
            )
        except EntityNotFoundError:
            raise HTTPException(status_code=404, detail="任务不存在")
        except (DomainValidationError, InvalidJobStateError, ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    @app.post("/api/jobs/{job_id}/send")
    def send_job(job_id: str, req: SendJobRequest | None = None):
        try:
            return job_svc.start_send_from_command(
                SendJobCommand(
                    job_id=job_id,
                    volume_indices=req.volume_indices if req else None,
                )
            )
        except EntityNotFoundError:
            raise HTTPException(status_code=404, detail="任务不存在")
        except (MailDeliveryError, InvalidJobStateError, RuntimeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.get("/api/jobs/{job_id}/volumes/{volume_index}/download")
    def download_volume(job_id: str, volume_index: int):
        job = job_svc.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="任务不存在")
        for vol in job.volumes:
            if vol.volume_index == volume_index:
                fpath = Path(vol.file_path)
                if not fpath.is_file():
                    raise HTTPException(status_code=404, detail="输出文件已丢失，请重新打包")
                media = "application/pdf" if fpath.suffix.lower() == ".pdf" else "application/epub+zip"
                return FileResponse(fpath, media_type=media, filename=vol.filename)
        raise HTTPException(status_code=404, detail="分卷不存在")

    @app.post("/api/jobs/{job_id}/volumes/{volume_index}/reveal")
    def reveal_volume(job_id: str, volume_index: int):
        job = job_svc.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="任务不存在")
        for vol in job.volumes:
            if vol.volume_index == volume_index:
                reveal_file_in_explorer(Path(vol.file_path))
                return {"ok": True}
        raise HTTPException(status_code=404, detail="分卷不存在")

    @app.post("/api/jobs/{job_id}/open-output")
    def open_job_output(job_id: str):
        job = job_svc.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="任务不存在")
        out_dir = job_svc.job_output_dir(job_id, job.book_title)
        open_path_in_explorer(out_dir)
        return {"ok": True, "path": str(out_dir)}

    @app.delete("/api/jobs/{job_id}")
    def delete_job(job_id: str):
        job_svc.delete_job(job_id)
        return {"ok": True}

    return app


app = create_app()
