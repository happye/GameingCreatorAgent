"""Caption timing and independent audio fixtures for timeline export."""

from __future__ import annotations

import json
import math
import xml.etree.ElementTree as ElementTree
from fractions import Fraction
from pathlib import Path

import pytest
from test_timeline_export import EDL, segment

from gamingcreator.application.timeline_export import (
    ExportCaption,
    ExportGains,
    ExportLayer,
    ExportMusic,
    ExportNarration,
    ExportReferenceMix,
    captions_from_cues,
    to_fcpxml,
    to_otio,
    to_xmeml,
)
from gamingcreator.domain.creation_audio import GainPoint, envelope_db
from gamingcreator.domain.creation_subtitles import SubtitleCue

CAPTIONS = (
    ExportCaption(0, 15, "开场"),
    ExportCaption(30, 60, "第二句"),
)


def test_captions_from_cues_quantizes_and_drops_collapsed() -> None:
    cues = (
        SubtitleCue(Fraction(0), Fraction(1, 2), "半秒"),
        SubtitleCue(Fraction(0), Fraction(1, 10000), "tiny"),
    )
    captions = captions_from_cues(cues, 30)
    assert captions == (ExportCaption(0, 15, "半秒"),)


@pytest.mark.parametrize(("fps", "start", "end"), [(24, 3, 21), (30, 4, 26), (60, 8, 52)])
def test_timeline_captions_match_visible_srt_frames(fps: int, start: int, end: int) -> None:
    cues = (
        SubtitleCue(Fraction("0.120"), Fraction("0.860"), "对白"),
        SubtitleCue(Fraction("1.0001"), Fraction("1.001"), "首帧"),
        SubtitleCue(Fraction("1.001"), Fraction("1.002"), "帧间"),
    )
    assert captions_from_cues(cues, fps) == (
        ExportCaption(start, end, "对白"),
        ExportCaption(fps, fps + 1, "首帧"),
    )


def test_fcpxml_caption_nodes_and_stereo_channels() -> None:
    xml = to_fcpxml(EDL, "音字实验", captions=CAPTIONS, include_audio_track=True)
    root = ElementTree.fromstring(xml)
    captions = root.findall(".//asset-clip/caption")
    assert [c.findtext("text/text-style") for c in captions] == ["开场", "第二句"]
    assert all(c.get("lane") == "1" for c in captions)
    assert not root.findall(".//title")
    sources = root.findall(".//audio-channel-source")
    assert sources and all(s.get("srcCh") == "1,2" for s in sources)
    # Defaults without extras keep the legacy spine shape.
    plain = ElementTree.fromstring(to_fcpxml(EDL, "plain"))
    assert plain.find(".//caption") is None
    assert plain.find(".//audio-channel-source") is None


def test_otio_best_effort_audio_and_caption_tracks() -> None:
    timeline = json.loads(to_otio(EDL, "音字实验", captions=CAPTIONS, include_audio_track=True))
    tracks = timeline["tracks"]["children"]
    assert [t["name"] for t in tracks] == ["V1", "A1", "Captions"]
    assert tracks[1]["kind"] == "Audio"
    assert tracks[1]["metadata"]["gamingcreator"]["channels"] == 2
    assert tracks[1]["metadata"]["gamingcreator"]["importVerified"] is False
    assert [c["name"] for c in tracks[2]["children"]] == ["开场", "", "第二句"]
    assert timeline["metadata"]["gamingcreator"]["importVerified"] is False
    plain = json.loads(to_otio(EDL, "plain"))
    assert [t["name"] for t in plain["tracks"]["children"]] == ["V1"]


def test_otio_original_sound_inherits_speed_but_not_video_transitions() -> None:
    slow = segment(0, 60, speed=(1, 2))
    edit = {**EDL, "segments": [slow, *EDL["segments"][1:]]}
    project = json.loads(to_otio(edit, "原声变速", include_audio_track=True))
    video, original = project["tracks"]["children"]
    pictures = [child for child in video["children"] if child["OTIO_SCHEMA"] == "Clip.2"]
    assert len(video["children"]) == 5
    assert len(original["children"]) == 3
    assert [c["source_range"]["duration"]["value"] for c in original["children"]] == [57, 53, 27]
    for picture, sound, rate in zip(pictures, original["children"], (0.5, 2.0, 1.0), strict=True):
        assert sound["source_range"] == picture["source_range"]
        assert sound["media_references"] == picture["media_references"]
        assert sound["effects"] == picture["effects"]
        if rate == 1:
            assert sound["effects"] == []
        else:
            assert sound["effects"][0]["OTIO_SCHEMA"] == "LinearTimeWarp.1"
            assert sound["effects"][0]["time_scalar"] == rate
        assert sound["metadata"]["gamingcreator"]["importVerified"] is False


def test_caption_overlap_and_gaps_survive_cut_and_sequence_end() -> None:
    cues = (
        ExportCaption(131, 144, "末尾"),
        ExportCaption(56, 63, "跨切点 & 开场"),
        ExportCaption(58, 67, "并行"),
        ExportCaption(137, 160, "片外"),
    )
    timeline = json.loads(to_otio(EDL, "重叠字幕", captions=cues))
    tracks = timeline["tracks"]["children"][1:]
    assert [track["name"] for track in tracks] == ["Captions", "Captions 2"]
    found = {}
    for track in tracks:
        position = 0
        for child in track["children"]:
            time = child["source_range"]
            assert time["start_time"]["value"] == 0
            end = position + time["duration"]["value"]
            if child["OTIO_SCHEMA"] == "Clip.2":
                assert (
                    child["media_references"]["DEFAULT_MEDIA"]["OTIO_SCHEMA"]
                    == "MissingReference.1"
                )
                found[child["name"]] = (position, end)
            position = end
    assert found == {"跨切点 & 开场": (56, 63), "并行": (58, 67), "末尾": (131, 137)}
    root = ElementTree.fromstring(to_fcpxml(EDL, "重叠字幕", captions=cues))
    assert root.find(".//spine/clip/asset-clip/timeMap") is not None
    connected = {}
    for parent in root.find(".//spine"):
        for cue in parent.findall("caption"):
            offset = Fraction(parent.get("offset")[:-1]) + Fraction(cue.get("offset")[:-1])
            offset -= Fraction(parent.get("start")[:-1])
            end = offset + Fraction(cue.get("duration")[:-1])
            connected[cue.findtext("text/text-style")] = (offset * 30, end * 30)
    assert connected == found
    assert len({node.get("role") for node in root.iter("caption")}) == 2


def test_xmeml_best_effort_audio_track_and_caption_markers() -> None:
    root = ElementTree.fromstring(
        to_xmeml(EDL, "音字实验", captions=CAPTIONS, include_audio_track=True)
    )
    audio = root.find("./sequence/media/audio")
    assert audio is not None
    assert audio.findtext("numOutputChannels") == "2"
    clips = audio.findall("./track/clipitem")
    assert len(clips) == 3
    assert all(c.findtext("./sourcetrack/mediatype") == "audio" for c in clips)
    markers = root.findall("./sequence/marker")
    assert [(m.findtext("name"), m.findtext("in"), m.findtext("out")) for m in markers] == [
        ("开场", "0", "15"),
        ("第二句", "30", "60"),
    ]
    plain = ElementTree.fromstring(to_xmeml(EDL, "plain"))
    assert plain.find("./sequence/media/audio") is None
    assert plain.findall("./sequence/marker") == []


def test_layer_bundle_documents_keep_relative_assets_stacking_and_clock() -> None:
    layers = (
        ExportLayer("layer-01.mov", 48, 76, 1280, 720),
        ExportLayer("layer-02.mov", 58, 100, 1280, 720),
    )
    subtitle = (ExportCaption(59, 70, "字幕在图层上方"),)
    fcpxml = ElementTree.fromstring(
        to_fcpxml(EDL, "layers", 1280, 720, captions=subtitle, layers=layers)
    )
    assert [
        element.get("src")
        for element in fcpxml.findall("./resources/asset[@id='overlay-1']/media-rep")
    ] == ["layers/layer-01.mov"]
    stack = []
    for parent in fcpxml.find(".//sequence/spine"):
        for clip in parent.findall("asset-clip[@srcEnable='video']"):
            start = Fraction(clip.get("offset")[:-1]) - Fraction(parent.get("start")[:-1])
            start += Fraction(parent.get("offset")[:-1])
            stack.append((clip.get("lane"), start * 30, Fraction(clip.get("duration")[:-1]) * 30))
    assert stack == [("1", 48, 28), ("2", 58, 42)]
    assert fcpxml.find(".//caption").get("lane") == "3"
    assert fcpxml.find(".//spine/clip/asset-clip/timeMap") is not None

    premiere = ElementTree.fromstring(to_xmeml(EDL, "layers", layers=layers))
    canvas = premiere.find(".//sequence/media/video/format/samplecharacteristics")
    assert (canvas.findtext("width"), canvas.findtext("height")) == ("1280", "720")
    original, *extras = premiere.findall(".//sequence/media/video/track")
    assert len(original.findall("clipitem")) == 3
    for track, layer in zip(extras, layers, strict=True):
        clip = track.find("clipitem")
        assert (int(clip.findtext("start")), int(clip.findtext("end"))) == (layer.start, layer.end)
        assert clip.findtext("alphatype") == "straight"
        assert clip.findtext("file/pathurl") == layer.url

    timeline = json.loads(to_otio(EDL, "layers", captions=subtitle, layers=layers))
    assert [track["name"] for track in timeline["tracks"]["children"]] == [
        "V1",
        "layer-01.mov",
        "layer-02.mov",
        "Captions",
    ]
    for track, layer in zip(timeline["tracks"]["children"][1:3], layers, strict=True):
        gap, clip = track["children"]
        assert gap["source_range"]["duration"]["value"] == layer.start
        assert clip["source_range"]["duration"]["value"] == layer.frames
        assert clip["media_references"]["DEFAULT_MEDIA"]["target_url"] == layer.url


def test_reference_mix_replaces_dry_audio_without_changing_video_duration() -> None:
    voice = ExportNarration("voice.wav", 5, 48_000, 1, 2, 48_000)
    music = ExportMusic("music.wav", "Tune", Fraction(2), 48_000, 2)
    mix = ExportReferenceMix(137 * 1600)
    options = dict(include_audio_track=True, narration=voice, music=music, reference_mix=mix)
    fcp = ElementTree.fromstring(to_fcpxml(EDL, "mix", **options))
    media = fcp.find("./resources/asset[@id='dry-mix']/media-rep")
    assert media.get("src") == "mix-reference.wav"
    assert not fcp.findall(".//audio-channel-source")
    for clip in fcp.findall(".//asset-clip"):
        assert clip.get("srcEnable") == ("audio" if clip.get("ref") == "dry-mix" else "video")
    assert fcp.find(".//spine//asset-clip[@ref='dry-mix']").get("duration") == "137/30s"
    premiere = ElementTree.fromstring(to_xmeml(EDL, "mix", **options))
    (audio,) = premiere.findall("./sequence/media/audio/track/clipitem")
    assert audio.findtext("start") == "0" and audio.findtext("end") == "137"
    assert audio.findtext("file/pathurl") == "mix-reference.wav"
    assert premiere.findtext("./sequence/duration") == "137"
    otio = json.loads(to_otio(EDL, "mix", **options))
    (track,) = [track for track in otio["tracks"]["children"] if track["kind"] == "Audio"]
    (clip,) = track["children"]
    assert clip["source_range"]["duration"]["value"] == 219_200
    assert clip["source_range"]["duration"]["rate"] == 48_000
    assert clip["media_references"]["DEFAULT_MEDIA"]["target_url"] == "mix-reference.wav"


def test_xmeml_music_loops_on_independent_track_to_rendered_end(tmp_path: Path) -> None:
    path = tmp_path / "配乐 & one.wav"
    music = ExportMusic(str(path), "配乐 <开场> & 收尾\uffff", Fraction(451, 300), 44_100, 2, 24)
    narration = ExportNarration("voice.wav", 3, 48_000, 1, 2, 48_000)
    root = ElementTree.fromstring(
        to_xmeml(EDL, "独立配乐", include_audio_track=True, narration=narration, music=music)
    )
    original, voice, bgm = root.findall("./sequence/media/audio/track")
    assert len(original.findall("clipitem")) == 3
    assert voice.findtext("./clipitem/name") == "Narration (dry)"
    clips = bgm.findall("clipitem")
    assert [
        tuple(clip.findtext(field) for field in ("start", "end", "in", "out")) for clip in clips
    ] == [
        ("0", "45", "0", "45"),
        ("45", "90", "0", "45"),
        ("90", "135", "0", "45"),
        ("135", "137", "0", "2"),
    ]
    assert all(clip.findtext("name") == "配乐 <开场> & 收尾\ufffd" for clip in clips)
    ids = [clip.get("id") for clip in root.findall(".//clipitem")]
    assert len(ids) == len(set(ids))
    source, *references = bgm.findall("./clipitem/file")
    assert source.findtext("pathurl") == path.resolve().as_uri()
    assert source.findtext("duration") == "45"
    assert source.findtext("./media/audio/channelcount") == "2"
    assert source.findtext("./media/audio/samplecharacteristics/samplerate") == "44100"
    assert source.findtext("./media/audio/samplecharacteristics/depth") == "24"
    assert all(ref.get("id") == source.get("id") and not len(ref) for ref in references)


def test_xmeml_music_without_original_or_known_sample_depth() -> None:
    music = ExportMusic("music.mp3", "Music", Fraction(10), 48_000, 1)
    root = ElementTree.fromstring(to_xmeml(EDL, "只配乐", music=music))
    (track,) = root.findall("./sequence/media/audio/track")
    (clip,) = track.findall("clipitem")
    assert clip.findtext("out") == "137"
    assert clip.findtext("./file/duration") == "300"
    assert clip.find("./file/media/audio/samplecharacteristics/depth") is None


def test_xmeml_rejects_music_outside_loop_bounds() -> None:
    with pytest.raises(ValueError, match="配乐短于一帧"):
        to_xmeml(EDL, "短配乐", music=ExportMusic("tiny.wav", "Music", Fraction(1, 31), 48_000, 1))

    row = {
        **EDL["segments"][0],
        "outputFrames": 10_001,
        "endUs": 333_400_000,
        "sourceDurationUs": 333_400_000,
    }
    with pytest.raises(ValueError, match="配乐循环超过 10000 段"):
        to_xmeml(
            {**EDL, "segments": [row]},
            "循环太多",
            music=ExportMusic("tiny.wav", "Music", Fraction(1, 30), 48_000, 1),
        )


def test_fcpxml_connects_dry_audio_on_sequence_clock_across_retiming(tmp_path: Path) -> None:
    voice_path = tmp_path / "旁白.wav"
    music_path = tmp_path / "配乐 & 歌.wav"
    narration = ExportNarration(str(voice_path), 75, 22_050, 1, 2, 22_051)
    music = ExportMusic(str(music_path), "首曲 & \uffff", Fraction(57, 30), 48_000, 2)
    root = ElementTree.fromstring(
        to_fcpxml(EDL, "干声交接", include_audio_track=True, narration=narration, music=music)
    )
    resources = {item.get("id"): item for item in root.findall("./resources/asset")}
    for role, path in (("dialogue", voice_path), ("music", music_path)):
        resource = resources[f"dry-{role}"]
        assert resource.get("hasAudio") == "1" and resource.get("hasVideo") is None
        assert resource.find("media-rep").get("src") == path.as_uri()
    assert resources["dry-music"].get("name") == "首曲 & \ufffd"
    primary = root.find(".//sequence/spine")
    assert [clip.tag for clip in primary] == [
        "asset-clip",
        "transition",
        "clip",
        "transition",
        "asset-clip",
    ]
    retimed = primary.find("./clip/asset-clip")
    points = retimed.findall("./timeMap/timept")
    assert points[0].get("time") == points[0].get("value") == retimed.get("start")
    assert Fraction(points[-1].get("time")[:-1]) - Fraction(points[0].get("time")[:-1]) == Fraction(
        53, 30
    )
    assert not primary.findall("./asset-clip[@lane]")
    audio = []
    for parent in primary:
        for child in parent.findall("asset-clip[@lane]"):
            offset = Fraction(parent.get("offset")[:-1]) + Fraction(child.get("offset")[:-1])
            offset -= Fraction(parent.get("start")[:-1])
            assert child.get("start") == "0s" and child.get("srcEnable") == "audio"
            audio.append(
                (
                    child.get("audioRole"),
                    child.get("lane"),
                    offset * 30,
                    Fraction(child.get("duration")[:-1]),
                )
            )
    assert sorted(audio) == [
        ("dialogue", "-1", 75, Fraction(22_051, 22_050)),
        ("music", "-2", 0, Fraction(57, 30)),
        ("music", "-2", 57, Fraction(57, 30)),
        ("music", "-2", 114, Fraction(23, 30)),
    ]

    fractional_source = {**EDL["segments"][0], "startUs": 12_345}
    unaligned = ElementTree.fromstring(
        to_fcpxml({**EDL, "segments": [fractional_source]}, "subframe", music=music)
    )
    wrapper = unaligned.find(".//spine/clip")
    assert wrapper.get("start") == "0s"
    assert wrapper.find("asset-clip[@ref='a1']").get("start") == "2469/200000s"
    assert wrapper.find("asset-clip[@lane='-2']").get("offset") == "0s"


def test_otio_dry_tracks_preserve_narration_samples_and_music_frames(tmp_path: Path) -> None:
    voice = tmp_path / "旁白.wav"
    music = tmp_path / "配乐.wav"
    project = json.loads(
        to_otio(
            EDL,
            "干声交接",
            include_audio_track=True,
            narration=ExportNarration(str(voice), 75, 22_050, 1, 2, 22_051),
            music=ExportMusic(str(music), "Music", Fraction(451, 300), 48_000, 2),
        )
    )
    video, original, dialogue, bgm = project["tracks"]["children"]
    assert [track["name"] for track in (video, original, dialogue, bgm)] == [
        "V1",
        "A1",
        "Narration (dry)",
        "Music (dry)",
    ]
    assert all(
        not item["effects"]
        for track in (dialogue, bgm)
        for item in track["children"]
        if item["OTIO_SCHEMA"] == "Clip.2"
    )
    gap, voice_clip = dialogue["children"]
    assert gap["OTIO_SCHEMA"] == "Gap.1" and gap["source_range"]["duration"]["value"] == 75
    assert voice_clip["source_range"]["duration"] == {
        "OTIO_SCHEMA": "RationalTime.1",
        "value": 22_051,
        "rate": 22_050,
    }
    assert voice_clip["media_references"]["DEFAULT_MEDIA"]["target_url"] == voice.as_uri()
    assert [clip["source_range"]["duration"]["value"] for clip in bgm["children"]] == [
        45,
        45,
        45,
        2,
    ]
    assert {
        clip["media_references"]["DEFAULT_MEDIA"]["target_url"] for clip in bgm["children"]
    } == {music.as_uri()}


def test_static_gains_are_per_clip_in_fcpxml_and_track_metadata_only_in_otio() -> None:
    narration = ExportNarration("voice.wav", 75, 22_050, 1, 2, 22_051)
    music = ExportMusic("music.wav", "Tune", Fraction(2), 48_000, 2)
    gains = ExportGains(source_db=-4.25, narration_db=-6, music_db=-12.5)
    root = ElementTree.fromstring(
        to_fcpxml(
            EDL, "静态分轨", include_audio_track=True, narration=narration, music=music, gains=gains
        )
    )
    seen = []
    for clip in root.findall(".//asset-clip"):
        (volume,) = clip.findall("./adjust-volume")
        expected = {"dry-dialogue": "-6dB", "dry-music": "-12.5dB"}.get(clip.get("ref"), "-4.25dB")
        assert volume.get("amount") == expected
        # Intrinsic changes come after timing but before connected clips and audio routing.
        assert list(clip).index(volume) == (1 if clip.find("./timeMap") is not None else 0)
        seen.append(expected)
    assert seen.count("-4.25dB") == 3
    assert seen.count("-6dB") == 1
    assert seen.count("-12.5dB") == 3

    timeline = json.loads(
        to_otio(
            EDL, "静态分轨", include_audio_track=True, narration=narration, music=music, gains=gains
        )
    )
    audio = [t for t in timeline["tracks"]["children"] if t["kind"] == "Audio"]
    assert [t["metadata"]["gamingcreator"]["gainDb"] for t in audio] == [-4.25, -6, -12.5]
    assert all(
        not t["effects"] and not t["metadata"]["gamingcreator"]["importVerified"] for t in audio
    )
    assert "gainDb" not in json.dumps(timeline["tracks"]["children"][0])
    assert all("gainDb" not in json.dumps(t["children"]) for t in audio)


def test_xmeml_linear_levels_follow_each_source_voice_and_last_short_loop() -> None:
    narration = ExportNarration("voice.wav", 75, 22_050, 1, 2, 22_051)
    music = ExportMusic("music.wav", "Tune", Fraction(2), 48_000, 2)
    root = ElementTree.fromstring(
        to_xmeml(
            EDL,
            "分轨静态音量",
            include_audio_track=True,
            narration=narration,
            music=music,
            gains=ExportGains(-4.25, -6, -60),
        )
    )
    tracks = root.findall("./sequence/media/audio/track")
    assert [len(track.findall("clipitem")) for track in tracks] == [3, 1, 3]
    assert tracks[2].findall("clipitem")[-1].findtext("out") == "17"
    for track, db in zip(tracks, (-4.25, -6, -60), strict=True):
        for clip in track.findall("clipitem"):
            (effect,) = clip.findall("filter/effect")
            assert effect.findtext("name") == "Audio Levels"
            assert effect.findtext("effectid") == "audiolevels"
            assert effect.findtext("mediatype") == "audio"
            assert effect.findtext("pproBypass") == "false"
            (param,) = effect.findall("parameter")
            assert param.findtext("parameterid") == "level"
            assert param.findtext("name") == "Level"
            assert 20 * math.log10(float(param.findtext("value") or "nan")) == pytest.approx(db)
            assert not param.findall("keyframe")
    assert not root.findall("./sequence/media/video//effect[effectid='audiolevels']")


def test_reference_mix_and_unity_do_not_get_extra_volume() -> None:
    original = ElementTree.fromstring(to_fcpxml(EDL, "原声", include_audio_track=True))
    assert not original.findall(".//adjust-volume")
    plain = json.loads(to_otio(EDL, "原声", include_audio_track=True))
    assert plain["tracks"]["children"][1]["metadata"]["gamingcreator"]["gainDb"] == 0
    gains = ExportGains(-60, -20, -12)
    mix = ExportReferenceMix(137 * 1600)
    merged = to_fcpxml(EDL, "参考混音", include_audio_track=True, reference_mix=mix, gains=gains)
    assert not ElementTree.fromstring(merged).findall(".//adjust-volume")
    assert "gainDb" not in to_otio(
        EDL, "参考混音", include_audio_track=True, reference_mix=mix, gains=gains
    )
    assert "adjust-volume" not in to_fcpxml(EDL, "静音轨未交接", gains=gains)
    assert "audiolevels" not in to_xmeml(EDL, "原声", include_audio_track=True)
    assert "audiolevels" not in to_xmeml(EDL, "无原声", gains=gains)
    assert "audiolevels" not in to_xmeml(
        EDL, "参考混音", include_audio_track=True, reference_mix=mix, gains=gains
    )


@pytest.mark.parametrize("value", [1, -61, float("nan"), float("-inf"), True, "-3dB"])
def test_track_gain_reuses_original_mixer_limits(value) -> None:
    for field in ("source_db", "narration_db", "music_db"):
        with pytest.raises(ValueError):
            ExportGains(**{field: value})


def _cuts(fps: int) -> dict:
    clips = [segment(start, 90) for start in (8_500_000, 1_500_000)]
    for i, row in enumerate(clips):
        row.update(outputStartFrame=3 * fps * i, outputFrames=3 * fps)
    return {"fpsNumerator": fps, "fpsDenominator": 1, "segments": clips}


@pytest.mark.parametrize("fps", [24, 30, 60])
@pytest.mark.parametrize("at_cut", [False, True])
def test_premiere_audio_levels_follow_each_source_clock(fps: int, at_cut: bool) -> None:
    points = [GainPoint(5, -13.1), GainPoint(4 * fps, -0.2)]
    if at_cut:
        points.insert(1, GainPoint(3 * fps, -3.5))
    xml = to_xmeml(
        _cuts(fps),
        "原声",
        include_audio_track=True,
        source_envelope=tuple(points),
        gains=ExportGains(-3.25),
    )
    root = ElementTree.fromstring(xml)
    clips = root.findall("./sequence/media/audio/track/clipitem")
    assert len(clips) == 2
    for index, clip in enumerate(clips):
        start = int(clip.findtext("in"))
        (param,) = clip.findall("./filter/effect[effectid='audiolevels']/parameter")
        assert param.find("value") is None
        keys = param.findall("keyframe")
        offsets = [int(key.findtext("when")) - start for key in keys]
        assert offsets == [0, 5 if index == 0 else fps, 3 * fps]
        for key, offset in zip(keys, offsets, strict=True):
            db = 20 * math.log10(float(key.findtext("value")))
            assert db == pytest.approx(-3.25 + envelope_db(tuple(points), index * 3 * fps + offset))


@pytest.mark.parametrize("fps", [24, 30, 60])
@pytest.mark.parametrize("at_cut", [True, False])
def test_fcpxml_source_curve_is_clip_local_and_adds_static_gain_once(
    fps: int, at_cut: bool
) -> None:
    edl = _cuts(fps)
    points = [GainPoint(5, -13.1), GainPoint(4 * fps, -0.2)]
    if at_cut:
        points.insert(1, GainPoint(3 * fps, -3.5))
    root = ElementTree.fromstring(
        to_fcpxml(
            edl,
            "音量",
            include_audio_track=True,
            source_envelope=tuple(points),
            gains=ExportGains(-3.25, -5, -12),
            music=ExportMusic("music.wav", "Tune", Fraction(2), 48000, 2),
            narration=ExportNarration("voice.wav", 21, 22050, 1, 2, 22050),
        )
    )
    clips = root.findall(".//spine/asset-clip")
    assert len(clips) == 2
    for index, clip in enumerate(clips):
        (volume,) = clip.findall("./adjust-volume")
        assert volume.get("amount") is None
        assert list(clip)[0] is volume
        (param,) = volume.findall("./param")
        assert param.attrib == {"name": "amount"}
        keys = param.findall("./keyframeAnimation/keyframe")
        start = Fraction((clip.get("start") or "").removesuffix("s"))
        times = [Fraction(k.attrib["time"].removesuffix("s")) for k in keys]
        assert times == [start, start + (Fraction(5, fps) if index == 0 else 1), start + 3]
        for key, time in zip(keys, times, strict=True):
            assert key.get("curve") == key.get("interp") == "linear"
            output = (time - start) * fps + index * 3 * fps
            expected = -3.25 + envelope_db(tuple(points), float(output))
            assert float(key.attrib["value"].removesuffix("dB")) == pytest.approx(expected)
    assert len(root.findall(".//keyframeAnimation")) == 2
    assert [
        node.get("amount") for node in root.findall(".//asset-clip/asset-clip/adjust-volume")
    ].count("-12dB") == 3
    assert root.find(".//asset-clip[@ref='dry-dialogue']/adjust-volume").get("amount") == "-5dB"


@pytest.mark.parametrize(
    "change",
    [
        {"outputStartFrame": 91},
        {"speed": {"numerator": 2, "denominator": 1}},
        {"transitionIn": {"type": "crossfade", "frames": 2}},
        {"endUs": 4_499_999},
        {"sourceDurationUs": 4_000_000},
        {"startUs": 1_500_001, "endUs": 4_500_001},
    ],
)
def test_fcpxml_uncertain_clock_keeps_only_original_static_gain(change: dict) -> None:
    edl = _cuts(30)
    edl["segments"][1].update(change)
    kwargs = dict(include_audio_track=True, gains=ExportGains(-2))
    assert to_fcpxml(edl, "x", source_envelope=(GainPoint(30, -2),), **kwargs) == to_fcpxml(
        edl, "x", **kwargs
    )
    assert to_xmeml(edl, "x", source_envelope=(GainPoint(30, -2),), **kwargs) == to_xmeml(
        edl, "x", **kwargs
    )


@pytest.mark.parametrize(
    ("edit", "music"),
    [
        ({"endUs": 7_500_001}, None),
        ({"transitionIn": {"type": "crossfade", "frames": 2}}, None),
        ({}, ExportMusic("music.wav", "Tune", Fraction(2), 48000, 2)),
    ],
    ids=["inexact-source-end", "overlapping-clips", "independent-music"],
)
def test_fcpxml_retimed_volume_leaves_unmatched_clocks_unedited(edit, music) -> None:
    edl = _cuts(30)
    edl["segments"][1].update(speed={"numerator": 2, "denominator": 1}, endUs=7_500_000)
    edl["segments"][1].update(edit)
    kwargs = dict(
        include_audio_track=True,
        retimed_source_audio_only=True,
        gains=ExportGains(-3),
        music=music,
    )
    assert to_fcpxml(edl, "x", source_envelope=(GainPoint(30, -2),), **kwargs) == to_fcpxml(
        edl, "x", **kwargs
    )


def test_fcpxml_source_curve_excludes_wav_video_only_and_unsupported_points() -> None:
    edl = _cuts(30)
    gain = ExportGains(-2)
    point = (GainPoint(30, -58),)
    assert "adjust-volume" not in to_fcpxml(edl, "x", source_envelope=point, gains=gain)
    assert "adjust-volume" not in to_fcpxml(
        edl,
        "x",
        include_audio_track=True,
        reference_mix=ExportReferenceMix(180 * 1600),
        source_envelope=point,
        gains=gain,
    )
    xml = to_fcpxml(edl, "x", include_audio_track=True, gains=gain, source_envelope=point)
    assert xml.count('value="-60dB"') == 5
    expected = to_fcpxml(edl, "x", include_audio_track=True, gains=gain)
    for points in [
        (GainPoint(180, -3),),
        (GainPoint(3, -59),),
        point * 2,
        tuple(GainPoint(i, -1) for i in range(65)),
    ]:
        assert (
            to_fcpxml(edl, "x", include_audio_track=True, gains=gain, source_envelope=points)
            == expected
        )


def _silence(row):
    return row["sourcePath"], row["sourceSha256"]


def _silent_middle(retimed):
    if retimed:
        first = segment(0, 60)
        silent = segment(5_000_000, 60, (2, 1), ("crossfade", 7), "C:/footage/silent.mp4")
        last = segment(9_000_000, 30, transition=("crossfade", 6))
    else:
        first = segment(0, 57)
        silent = segment(5_000_000, 53, source="C:/footage/silent.mp4")
        last = segment(9_000_000, 27)
    silent["sourceSha256"] = "b" * 64
    return {**EDL, "segments": [first, silent, last]}, silent


@pytest.mark.parametrize("retimed", [False, True], ids=["cuts", "speed-and-dissolves"])
def test_otio_known_silent_cuts_do_not_slide_source_sound_or_remove_independent_lanes(
    retimed,
) -> None:
    edit, silent = _silent_middle(retimed)
    options = dict(
        include_audio_track=True,
        captions=CAPTIONS,
        narration=ExportNarration("voice.wav", 5, 48_000, 1, 2, 48_000),
        music=ExportMusic("music.wav", "Tune", Fraction(2), 48_000, 2),
        gains=ExportGains(-4, -6, -12),
    )
    legacy = json.loads(to_otio(edit, "音轨", **options))
    timeline = json.loads(
        to_otio(edit, "音轨", known_silent_sources=frozenset({_silence(silent)}), **options)
    )
    old, current = (data["tracks"]["children"] for data in (legacy, timeline))
    assert [track["name"] for track in current] == [track["name"] for track in old]
    assert current[:1] + current[2:] == old[:1] + old[2:]
    assert current[1]["metadata"] == old[1]["metadata"]
    first_clip, gap, last_clip = current[1]["children"]
    assert first_clip == old[1]["children"][0] and last_clip == old[1]["children"][2]
    assert gap["OTIO_SCHEMA"] == "Gap.1" and not gap["effects"] and "media_references" not in gap
    assert [row["source_range"]["duration"]["value"] for row in current[1]["children"]] == [
        57,
        53,
        27,
    ]
    all_silent = frozenset(_silence(row) for row in edit["segments"])
    muted = json.loads(to_otio(edit, "音轨", known_silent_sources=all_silent, **options))
    assert muted["metadata"]["gamingcreator"]["audioTrack"] == "none"
    assert muted["tracks"]["children"] == old[:1] + old[2:]
    reference = ExportReferenceMix(137 * 1600)
    assert to_otio(
        edit, "混音", reference_mix=reference, known_silent_sources=all_silent, **options
    ) == to_otio(edit, "混音", reference_mix=reference, **options)


def test_otio_ambiguous_shared_path_never_infers_silence() -> None:
    first = segment(0, 60)
    conflict = {**EDL, "segments": [first, {**segment(2_000_000, 52), "sourceSha256": "b" * 64}]}
    known = frozenset({_silence(first)})
    assert to_otio(
        conflict, "旧版", include_audio_track=True, known_silent_sources=known
    ) == to_otio(conflict, "旧版", include_audio_track=True)


@pytest.mark.parametrize("fps", [24, 30, 60])
@pytest.mark.parametrize("retimed", [False, True], ids=["cuts", "speed-and-dissolves"])
def test_otio_reader_keeps_next_source_at_the_cut_after_a_silent_gap(fps, retimed) -> None:
    otio = pytest.importorskip("opentimelineio")
    edit, silent = _silent_middle(retimed)
    segments = edit["segments"]
    for row in segments:
        speed = Fraction(row["speed"]["numerator"], row["speed"]["denominator"])
        row["endUs"] = row["startUs"] + int(row["outputFrames"] * speed * 1_000_000 / fps)
    data = to_otio(
        {"fpsNumerator": fps, "segments": segments},
        "静音段时钟",
        include_audio_track=True,
        known_silent_sources=frozenset({_silence(silent)}),
    )
    cut = otio.adapters.read_from_string(data, adapter_name="otio_json")
    video, sound = cut.tracks
    assert isinstance(sound[1], otio.schema.Gap)
    assert sound.duration() == video.duration() == otio.opentime.RationalTime(137, fps)
    pictures = [item for item in video if isinstance(item, otio.schema.Clip)]
    for index, (offset, duration) in enumerate([(0, 57), (57, 53), (110, 27)]):
        assert sound[index].range_in_parent() == pictures[index].range_in_parent()
        assert sound[index].range_in_parent().start_time == otio.opentime.RationalTime(offset, fps)
        assert sound[index].duration() == otio.opentime.RationalTime(duration, fps)
    assert sound[2].source_range.start_time == otio.opentime.RationalTime(
        9 * fps + (3 if retimed else 0), fps
    )


@pytest.mark.parametrize("retimed", [False, True], ids=["cuts", "speed-and-dissolves"])
def test_premiere_skips_silent_file_audio_and_keeps_offsets_and_dry_tracks(retimed) -> None:
    edit, silent = _silent_middle(retimed)
    options = dict(
        include_audio_track=True,
        captions=CAPTIONS,
        narration=ExportNarration("voice.wav", 5, 48_000, 1, 2, 48_000),
        music=ExportMusic("music.wav", "Tune", Fraction(2), 48_000, 2),
        gains=ExportGains(-4, -6, -12),
    )
    legacy = ElementTree.fromstring(to_xmeml(edit, "轨道", **options))
    root = ElementTree.fromstring(
        to_xmeml(edit, "轨道", known_silent_sources=frozenset({_silence(silent)}), **options)
    )
    assert root.findtext("./sequence/duration") == "137"
    video = root.findall("./sequence/media/video/track/clipitem")
    assert [item.find("file").get("id") for item in video] == ["file-1", "file-2", "file-1"]
    assert video[0].find("file/media/audio") is not None
    assert (
        video[1].find("file/media/audio") is None and video[1].find("file/media/video") is not None
    )
    audio = root.findall("./sequence/media/audio/track")
    clips = audio[0].findall("clipitem")
    assert [(c.get("id"), c.findtext("start"), c.findtext("end")) for c in clips] == [
        ("audio-1", "0", "57"),
        ("audio-3", "110", "137"),
    ]
    assert all(c.find("file").get("id") == "file-1" for c in clips)
    old = legacy.findall("./sequence/media/audio/track")
    assert list(map(ElementTree.tostring, old[1:])) == list(map(ElementTree.tostring, audio[1:]))
    assert list(map(ElementTree.tostring, legacy.findall("./sequence/marker"))) == list(
        map(ElementTree.tostring, root.findall("./sequence/marker"))
    )
    known = frozenset(_silence(row) for row in edit["segments"])
    all_silent = ElementTree.fromstring(
        to_xmeml(edit, "静音", known_silent_sources=known, include_audio_track=True)
    )
    assert all_silent.find(".//audio") is None
    assert len(all_silent.findall("./sequence/media/video/track/clipitem")) == 3
    unknown = frozenset({_silence({**silent, "sourceSha256": "f" * 64})})
    assert to_xmeml(edit, "旧版", known_silent_sources=unknown, **options) == to_xmeml(
        edit, "旧版", **options
    )
