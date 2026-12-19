from kindle_helper.sorting import chinese_to_int, natural_sort_key


def test_chinese_to_int():
    assert chinese_to_int("一") == 1
    assert chinese_to_int("十") == 10
    assert chinese_to_int("十一") == 11
    assert chinese_to_int("二十三") == 23
    assert chinese_to_int("一百零五") == 105
    assert chinese_to_int("两") == 2


def test_arabic_and_chinese_natural_sort():
    items = [
        "第10话/10.png",
        "第2话/2.png",
        "第2话/10.png",
        "第2话/1.png",
        "第1话/01.png",
        "第一话/00.png",
        "第十话/01.png",
        "第二话/01.png",
    ]
    sorted_items = sorted(items, key=natural_sort_key)
    assert sorted_items.index("第2话/1.png") < sorted_items.index("第2话/2.png") < sorted_items.index("第2话/10.png")
    assert sorted_items.index("第一话/00.png") < sorted_items.index("第二话/01.png") < sorted_items.index("第十话/01.png")


def test_cover_and_back_cover_priority():
    items = [
        "第2话/01.jpg",
        "封底.jpg",
        "第1话/02.jpg",
        "第1话/01.jpg",
        "cover.jpg",
        "番外/01.jpg",
    ]
    sorted_items = sorted(items, key=natural_sort_key)
    assert sorted_items[0] == "cover.jpg"
    assert sorted_items[1] == "第1话/01.jpg"
    assert sorted_items[2] == "第1话/02.jpg"
    assert sorted_items[3] == "第2话/01.jpg"
    assert sorted_items[4] == "番外/01.jpg"
    assert sorted_items[5] == "封底.jpg"
