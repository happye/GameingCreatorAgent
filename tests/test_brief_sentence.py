"""P019 one-sentence brief: only stated fields are filled; the sentence is kept as the objective."""

import pytest

from gamingcreator.application.brief_sentence import parse_brief_sentence


def fields(text):
    return parse_brief_sentence(text)["fields"]


def test_distinguish_voice_duration_format_corrections_and_topic_conflict():
    planned = fields("做45秒玩法展示，先发B站，再发抖音，最后发小红书。开头留3秒，口播30秒。")
    assert planned["platforms"] == ["bilibili", "douyin", "xiaohongshu"]
    assert planned["targetDuration"] == 45
    revised = fields("做60秒攻略，改成45秒高光，原来打算发抖音，改发B站和快手，不发抖音。")
    assert revised["contentType"] == "highlight" and revised["targetDuration"] == 45
    assert revised["platforms"] == ["bilibili", "kuaishou"]
    assert "exclude" not in revised
    partial = fields("做60秒攻略，开头改为3秒高光，口播改为30秒")
    assert partial["contentType"] == "guide" and partial["targetDuration"] == 60
    conflict = fields("发B站，要讲连击，不能讲连击。")
    assert conflict["mandatoryTopics"] == conflict["exclude"] == ["连击"]


def test_full_sentence():
    result = fields(
        "给新玩家做一个《漫画群星：大集结》1分钟的玩法展示，发B站，要有3V3和大乱斗，不要加载画面"
    )
    assert result == {
        "objective": "给新玩家做一个《漫画群星：大集结》1分钟的玩法展示，发B站，要有3V3和大乱斗，不要加载画面",
        "game": "漫画群星：大集结",
        "targetDuration": 60,
        "contentType": "feature_showcase",
        "platform": "bilibili",
        "mandatoryTopics": ["3V3", "大乱斗"],
        "exclude": ["加载画面"],
        "audience": "新玩家",
    }


@pytest.mark.parametrize(
    "text,seconds",
    [
        ("做个30秒的高光", 30),
        ("一分半的攻略", 90),
        ("半分钟抖音视频", 30),
        ("2分30秒解说", 150),
        ("做1分30秒的集锦，结尾加5秒字幕", 90),
        ("开头插入3秒片头，做1分半的集锦", 90),
        ("1 分钟 05 秒解说", 65),
        ("给新手做一个1分钟的攻略，开头5秒要有Boss战", 60),
        ("一分钟的高光，最后十秒不要加载画面", 60),
        ("片头 5 秒，剪成 2 分 30 秒", 150),
        ("5秒片头，总时长1分钟", 60),
        ("十五分钟实况精剪", 900),
        ("90s 集锦", 90),
        ("按稿子来做一个1:30的视频，要同时有BGM和配音", 90),
        ("剪成1分30的攻略，片头5秒", 90),
        ("做个 01：05 的 9:16 竖版视频", 65),
        ("总时长1：30，原片第2分钟之后开始", 90),
        ("原片1:30到2:30，剪成45秒", 45),
        ("片头1:30，整片2分30", 150),
        ("剪成90秒竖屏视频", 90),
        ("做个1分钟30个镜头", 60),
    ],
)
def test_durations(text, seconds):
    assert fields(text)["targetDuration"] == seconds


@pytest.mark.parametrize(
    "text,kind,platform",
    [
        ("Boss 通关攻略，发抖音", "guide", "douyin"),
        ("精彩集锦给小红书", "highlight", "xiaohongshu"),
        ("参加快手活动投稿", "campaign", "kuaishou"),
        ("新版本买量广告", "ad", None),
    ],
)
def test_type_and_platform(text, kind, platform):
    result = fields(text)
    assert result["contentType"] == kind
    assert result.get("platform") == platform


@pytest.mark.parametrize(
    "text,platforms,note",
    [
        ("发B站和抖音", ["bilibili", "douyin"], "平台：b站、抖音"),
        ("发B站和抖音，不发快手和小红书", ["bilibili", "douyin"], "平台：b站、抖音"),
        ("发B站和抖音，不要发到快手", ["bilibili", "douyin"], "平台：b站、抖音"),
        (
            "不发快手，发抖音和B站，也发 Bilibili 和红书",
            ["douyin", "bilibili", "xiaohongshu"],
            "平台：抖音、b站、小红书",
        ),
    ],
)
def test_platforms_follow_mention_order(text, platforms, note):
    result = parse_brief_sentence(text)
    assert result["fields"] == {
        "objective": text,
        "platform": platforms[0],
        "platforms": platforms,
    }
    assert result["recognized"] == [note]


def test_unstated_fields_are_not_invented():
    result = fields("随便剪一下")
    assert result == {"objective": "随便剪一下"}
    assert parse_brief_sentence("随便剪一下")["recognized"] == []


@pytest.mark.parametrize("bad", ["", "   ", None, "x" * 501, 3])
def test_refusals(bad):
    with pytest.raises(ValueError):
        parse_brief_sentence(bad)


def test_retest_sentence_from_2026_11_11():
    """The user's J1 sentence: topics across commas, type not taken from a topic, game by name."""
    text = "给新玩家做个漫画群星：大集结的3V3和1V1的玩法展示。发布到B站，要有可玩角色介绍，技能解说、玩法思路、游戏特色。"
    result = parse_brief_sentence(text, ["漫画群星：大集结", "代号：Atom"])["fields"]
    assert result["game"] == "漫画群星：大集结"
    assert result["contentType"] == "feature_showcase"
    assert result["platform"] == "bilibili"
    assert result["mandatoryTopics"] == ["可玩角色介绍", "技能解说", "玩法思路", "游戏特色"]


def test_topic_list_stops_at_another_instruction():
    result = fields("要有Boss战，发B站，30秒高光")
    assert result["mandatoryTopics"] == ["Boss战"] and result["platform"] == "bilibili"


@pytest.mark.parametrize("text", ["开头5秒要有Boss战", "第10秒加字幕", "30秒或60秒的高光"])
def test_local_or_uncertain_length_does_not_overwrite_duration(text):
    result = fields(text)
    assert result["objective"] == text
    assert "targetDuration" not in result


@pytest.mark.parametrize(
    "text,target",
    [
        ("只发 B 站，快手不发", "bilibili"),
        ("发 B 站，不要抖音和快手", "bilibili"),
        ("出B站版，抖音不要", "bilibili"),
        ("只发B站，排除快手和小红书", "bilibili"),
        ("不要把视频发布到抖音，发B站", "bilibili"),
        ("发B站，不要上抖音", "bilibili"),
        ("不要发布到抖音，只要 B站", "bilibili"),
        ("发B站和抖音，后来想想不要发抖音", "bilibili"),
        ("发B站不发抖音", "bilibili"),
        ("B站和抖音都不要发，只发快手", "kuaishou"),
        ("原来打算发小红书，改为只发抖音", "douyin"),
    ],
)
def test_platform_corrections_and_negated_lists(text, target):
    assert fields(text) == {"objective": text, "platform": target}


def test_negative_only_platform_does_not_select_an_alternative():
    assert fields("别发B站") == {"objective": "别发B站", "excludedPlatforms": ["bilibili"]}


@pytest.mark.parametrize(
    "text",
    [
        "保留 9:16 的画幅",
        "16:9 横版",
        "比分1:30",
        "从1分30开始，保留原片",
        "剪原片1:30～2:30",
        "30秒到60秒",
        "片头1:30",
        "成片1:30或2:00",
        "定位00:01:30",
        "晚上8:30剪辑",
        "定在18:30发布",
        "时长1:75",
        "时长1分75",
    ],
)
def test_timecode_aspect_ratio_and_range_are_not_output_duration(text):
    assert "targetDuration" not in fields(text)


@pytest.mark.parametrize(
    "sentence",
    [
        "保留开头旁白，把失败和最后一次成功交叉剪在一起，第二段短两秒",
        "把第2镜缩短2秒",
        "第2镜保留3秒",
        "中间镜头缩短一秒",
        "每个镜头不超过5秒",
        "片尾字幕显示5秒",
    ],
)
def test_local_edits_do_not_resize_the_entire_output(sentence):
    assert fields(sentence) == {"objective": sentence}


@pytest.mark.parametrize(
    "sentence, seconds",
    [
        ("5秒片头，10秒片尾，剪成1分钟", 60),
        ("片尾字幕显示5秒，按稿子做1:30视频", 90),
        ("不要一分钟，改成两分钟", 120),
        ("不要1:30，改成45秒", 45),
        ("时长改为90秒，不要60秒", 90),
        ("成片90秒，第二段短两秒", 90),
    ],
)
def test_target_corrections_do_not_become_excluded_topics(sentence, seconds):
    assert fields(sentence) == {"objective": sentence, "targetDuration": seconds}


def test_distinct_directives_and_negated_type():
    text = "不要做攻略，要做高光，发B站"
    assert fields(text) == {"objective": text, "contentType": "highlight", "platform": "bilibili"}
    text = "不要发抖音和快手，只发B站，别放剧情"
    assert fields(text) == {"objective": text, "platform": "bilibili", "exclude": ["剧情"]}
    text = "要有采集，以及战斗，保留开头旁白，把第2镜缩短2秒；别放剧情，必讲角色，去掉加载"
    assert fields(text) == {
        "objective": text,
        "mandatoryTopics": ["采集", "战斗", "角色"],
        "exclude": ["剧情", "加载"],
    }
    assert fields("要有人物移动，片头5秒加片名")["mandatoryTopics"] == ["人物移动"]
    assert fields("不要有Boss")["exclude"] == ["Boss"]


def test_platform_alternative_is_not_consent_to_both_and_explicit_change_replaces():
    for text in ("发B站或抖音", "不发抖音，发抖音"):
        assert fields(text) == {"objective": text, "platformConflict": True}
    for text in ("原计划发抖音，改发B站", "不发B站，改成发B站"):
        assert fields(text) == {"objective": text, "platform": "bilibili"}
