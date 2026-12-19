"""Fixed local FFmpeg renderer, preserving source clocks and publishing receipt last."""

import hashlib
import json
import logging
from collections.abc import Awaitable, Callable, Iterator, Sequence
from fractions import Fraction
from pathlib import Path

from gamingcreator.application.creation_subtitles import occupies_burn_frame, subtitle_layout
from gamingcreator.application.narration import NarrationArtifact
from gamingcreator.application.providers import CancellationContext
from gamingcreator.application.rendering import RenderClip, RenderPlan
from gamingcreator.domain.creation_audio import AudioMix, envelope_expression
from gamingcreator.domain.creation_narration import NarrationSelection, validate_narration_fit
from gamingcreator.domain.creation_overlays import CreationOverlays, overlay_pixel_geometry
from gamingcreator.domain.creation_presentation import (
    SUBTITLE_FONTS,
    PresentationOptions,
    safe_area_crop_filter,
)
from gamingcreator.domain.creation_subtitles import SubtitleCue, quantize_srt, serialize_srt
from gamingcreator.infrastructure.camera_filter import camera_filter
from gamingcreator.infrastructure.crossfade_render import compose_transitions, try_reclaim_join
from gamingcreator.infrastructure.ffmpeg_filters import filter_path, paired_ducking_inputs
from gamingcreator.infrastructure.ffmpeg_media import hash_source
from gamingcreator.infrastructure.local_paths import is_link, resolve_existing
from gamingcreator.infrastructure.media_process import run_media_process
from gamingcreator.infrastructure.music_library import _FORMATS, MusicLibrary, MusicTrack
from gamingcreator.infrastructure.narration_mix import (
    narration_filter,
    narration_receipt,
    verify_narration,
)
from gamingcreator.infrastructure.overlay_assets import OverlayAssetLibrary, resolve_overlay_assets
from gamingcreator.infrastructure.overlay_render import overlay_filters
from gamingcreator.infrastructure.proxy_media import reject_editing_proxy_source
from gamingcreator.infrastructure.render_limits import render_output_limit


def _trace_highlight_frame(path: Path, clip: RenderClip, source_us: int) -> tuple[str, int | None]:
    matched = None
    count = 0
    try:
        with path.open(encoding="ascii") as stream:
            for line in stream:
                index, timestamp, time_base = line.split()
                if int(index) != count or count >= clip.output_frames:
                    return "unknown", None
                seen = (
                    int(timestamp) * Fraction(time_base) - clip.asset.origin_seconds
                ) * 1_000_000
                if seen < 0 or seen >= clip.asset.duration_us:
                    return "unknown", None
                if seen.__floor__() == source_us and matched is None:
                    matched = count
                count += 1
    except (OSError, ValueError, ArithmeticError):
        return "unknown", None
    if count != clip.output_frames:
        return "unknown", None
    return ("missing", None) if matched is None else ("retained", matched)


def clip_filter(clip: RenderClip, fps: int, width: int, height: int) -> str:
    start = clip.asset.origin_seconds + Fraction(clip.source_range.start_us, 1_000_000)
    end = clip.asset.origin_seconds + Fraction(clip.source_range.end_us, 1_000_000)
    video = next(stream for stream in clip.asset.streams if stream.kind == "video")
    first = (start / video.time_base).__ceil__()
    last = (end / video.time_base).__ceil__()
    duration = Fraction(clip.output_frames, fps)
    speed_filter = (
        "" if clip.speed == 1 else f"setpts=PTS*{clip.speed.denominator}/{clip.speed.numerator},"
    )
    # copyts keeps the asset's original stream PTS; setpts maps its source origin to output zero.
    vf = (
        f"[0:{video.index}]trim=start_pts={first}:end_pts={last},"
        f"setpts=PTS-({start.numerator}/{start.denominator})/TB,"
        f"{speed_filter}fps={fps}:start_time=0,scale={width}:{height}:force_original_aspect_ratio=decrease,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p,"
        f"tpad=stop_mode=clone:stop=-1,trim=end_frame={clip.output_frames},"
        f"settb=expr=1/{fps},setpts=N{camera_filter(clip.camera, width, height, fps)}[v]"
    )
    audio = next((stream for stream in clip.asset.streams if stream.kind == "audio"), None)
    if (
        audio is not None
        and clip.speed != 1
        and (audio.start_seconds >= end or audio.end_seconds <= start)
    ):
        audio = None
    if audio is None:
        af = "anullsrc=r=48000:cl=stereo"
    else:
        af = (
            # Decoder audio filter PTS use the sample clock, not necessarily the
            # container stream time base (e.g. Matroska PCM uses millisecond packets).
            f"[0:{audio.index}]atrim=start={float(start):.12f}:end={float(end):.12f},"
            f"asetpts=PTS-({start.numerator}/{start.denominator})/TB,"
            "aresample=48000:async=1:first_pts=0,aformat=channel_layouts=stereo,apad"
        )
    if audio is not None and clip.speed != 1:
        # Fill source-clock gaps and the source tail before tempo conversion.
        source_duration = Fraction(clip.source_range.end_us - clip.source_range.start_us, 1_000_000)
        delay = min(max(audio.start_seconds - start, Fraction(0)), source_duration)
        # Tempo windows can smear a leading silent gap. Preserve the known stream
        # delay explicitly on the output sample clock instead of stretching silence.
        af += (
            f",atrim=start={float(delay):.12f}:end={float(source_duration):.12f},"
            # Normalize atempo's initial timestamp before adelay. Otherwise a late
            # source can lose most of its leading silence even with a full-length MP4.
            f"asetpts=N/SR/TB,atempo={float(clip.speed):.12f},asetpts=N/SR/TB,"
            f"adelay={round(delay / clip.speed * 48000)}S:all=1,apad"
        )
    return vf + ";" + af + f",atrim=end_sample={round(duration * 48000)},asetpts=N/SR/TB[a]"


WATERMARK_MAX_CHARS = 40


def _watermark_ass(text: str, width: int, height: int, duration: Fraction) -> str:
    """One semi-transparent top-right mark for the whole output; text is never ASS markup."""
    if not text or len(text) > WATERMARK_MAX_CHARS or any(c in text for c in "{}\\\n\r"):
        raise ValueError("Watermark text must be 1..40 plain characters.")
    seconds, cs = divmod((duration * 100).__ceil__(), 100)
    minutes, sec = divmod(seconds, 60)
    hours, minute = divmod(minutes, 60)
    margin = max(4, height // 40)
    return (
        f"[Script Info]\nScriptType: v4.00+\nPlayResX: {width}\nPlayResY: {height}\n"
        "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, "
        "Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Mark,Arial,{max(10, height // 30)},&H60FFFFFF,&H60FFFFFF,&H90000000,"
        f"&H00000000,1,0,0,0,100,100,0,0,1,1,0,9,{margin},{margin},{margin},1\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        f"Dialogue: 1,0:00:00.00,{hours}:{minute:02d}:{sec:02d}.{cs:02d},Mark,,0,0,0,,{text}\n"
    )


_BADGE_ALIGN = {
    "top-left": 7,
    "top-right": 9,
    "bottom-left": 1,
    "bottom-right": 3,
}


def _badge_ass(text: str, corner: str, width: int, height: int, duration: Fraction) -> str:
    """One opaque corner badge for the whole output; text is never ASS markup."""
    if corner not in _BADGE_ALIGN:
        raise ValueError("Unsupported badge corner.")
    if not text or len(text) > 24 or any(c in text for c in "{}\\\n\r"):
        raise ValueError("Badge text must be 1..24 plain characters.")
    seconds, cs = divmod((duration * 100).__ceil__(), 100)
    minutes, sec = divmod(seconds, 60)
    hours, minute = divmod(minutes, 60)
    margin = max(4, height // 40)
    align = _BADGE_ALIGN[corner]
    return (
        f"[Script Info]\nScriptType: v4.00+\nPlayResX: {width}\nPlayResY: {height}\n"
        "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, "
        "Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Badge,Arial,{max(12, height // 24)},&H00FFFFFF,&H00FFFFFF,&H80000000,"
        f"&H00000000,1,0,0,0,100,100,0,0,1,2,0,{align},{margin},{margin},{margin},1\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        f"Dialogue: 1,0:00:00.00,{hours}:{minute:02d}:{sec:02d}.{cs:02d},Badge,,0,0,0,,{text}\n"
    )


def _subtitle_size(style: str, height: int) -> int:
    return max(14, height // 13) if style == "large" else max(12, height // 18)


def _subtitle_style_line(
    style: str, height: int, font: str | None = None, color: str | None = None
) -> str:
    size = _subtitle_size(style, height)
    if style == "large":
        # Bigger bold text with a thicker outline, readable on a phone screen.
        rest = "&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,3,1"
    elif style == "boxed":
        # A dark grey box remains visible when subtitles land on black padding.
        rest = "&H60323232,&H60323232,0,0,0,0,100,100,0,0,3,6,0"
    else:
        rest = "&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,1,0"
    family = SUBTITLE_FONTS[font] if font is not None else "Arial"
    bgr = f"{color[5:7]}{color[3:5]}{color[1:3]}".upper() if color is not None else "FFFFFF"
    fill = f"&H00{bgr}"
    return f"Style: Default,{family},{size},{fill},{fill},{rest},2,4,4,4,1\n"


BurnEvent = tuple[Fraction, Fraction, str, int]


def _caption_pages(content: str, columns: int) -> list[str]:
    """libass cannot infer Chinese word boundaries. Keep breaks out of the spoken text."""
    lines = []
    for line in content.split("\n"):
        while len(line) > columns:
            split = next(
                (
                    i
                    for i in range(columns, columns // 2, -1)
                    if line[i - 1] in "，。！？；：、,;!?. "
                ),
                columns,
            )
            if line[split] in "，。！？；：、,;!?.”」" and split > 1:
                split -= 1
            lines.append(line[:split])
            line = line[split:]
        lines.append(line)
    return [r"\N".join(lines[i : i + 2]) for i in range(0, len(lines), 2)]


def caption_pages(
    start: Fraction, end: Fraction, content: str, width: int, height: int, style: str
) -> Iterator[tuple[Fraction, Fraction, str]]:
    columns = max(1, (width - 16) * 9 // (10 * _subtitle_size(style, height)))
    pages = _caption_pages(content, columns)
    # Times inside a sentence are estimates. Preserve both measured boundaries.
    total = sum(len(page.replace(r"\N", "")) for page in pages)
    used = 0
    previous = start
    for text in pages:
        used += len(text.replace(r"\N", ""))
        stop = start + (end - start) * used / total
        if int(previous * 100) == int(stop * 100):
            raise ValueError("字幕太长，当前显示时间无法容纳，请缩短文字或延长镜头。")
        yield previous, stop, text
        previous = stop


def _burn_ass(
    cues: tuple[SubtitleCue, ...],
    width: int,
    height: int,
    style: str = "standard",
    *,
    font: str | None = None,
    color: str | None = None,
    layout: Sequence[BurnEvent] | None = None,
) -> str:
    # Never interpret transcript text as ASS override commands.
    header = (
        f"[Script Info]\nScriptType: v4.00+\nPlayResX: {width}\nPlayResY: {height}\n"
        "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, "
        "Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        + _subtitle_style_line(style, height, font, color)
        + "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )

    def clock(time: Fraction) -> str:
        seconds, cs = divmod((time * 100).__floor__(), 100)
        minutes, sec = divmod(seconds, 60)
        hours, minute = divmod(minutes, 60)
        return f"{hours}:{minute:02d}:{sec:02d}.{cs:02d}"

    for start, end, content, lane in burn_events(cues) if layout is None else layout:
        margin = max(24, height // 8) * lane if lane else 4
        for previous, stop, text in caption_pages(start, end, content, width, height, style):
            header += f"Dialogue: 0,{clock(previous)},{clock(stop)},Default,,0,0,{margin},,{text}\n"
    return header


def burn_events(
    cues: tuple[SubtitleCue, ...], output_clock: tuple[int, int] | None = None
) -> Iterator[BurnEvent]:
    for start, end, cue, lane in subtitle_layout(cues, 100):
        if output_clock is not None and not occupies_burn_frame(start, end, *output_clock):
            continue
        yield start, end, escape_ass_text(cue.text), lane


def escape_ass_text(text: str) -> str:
    return text.translate(str.maketrans("\\{}", "＼｛｝"))


def _filter_path(path: Path) -> str:
    return filter_path(path)


def _source_gain(mix: AudioMix, fps: int) -> str:
    """Static source gain, then the keyframe envelope evaluated per audio frame."""
    chain = f"volume={mix.source_gain_db}dB"
    if mix.source_envelope:
        curve = envelope_expression(mix.source_envelope, fps)
        chain += f",volume='pow(10,({curve})/20)':eval=frame"
    return chain


def _mix_filter(mix: AudioMix, frames: int, fps: int, output: str = "mixed") -> str:
    duration = f"{frames / fps:.12f}"
    source = f"[0:a:0]{_source_gain(mix, fps)}[src]"
    if mix.bgm is None:
        return source + f";[src]anull[{output}]"
    music = (
        "[1:a:0]aresample=48000,aformat=channel_layouts=stereo,"
        f"asetpts=N/SR/TB,atrim=duration={duration},volume={mix.bgm.gain_db}dB[bgm]"
    )
    if mix.ducking == "source-v1":
        # Measure unattenuated source: lowering game volume must not disable ducking.
        source = f"[0:a:0]asplit=2[raw][key];[raw]{_source_gain(mix, fps)}[src]"
        music += ";" + paired_ducking_inputs("[bgm]", "[key]", "music")
        music += (
            ";[musicbed][musickey]sidechaincompress=threshold=0.015:ratio=12:attack=10:"
            "release=200:makeup=1:knee=1:detection=rms[ducked]"
        )
        label = "ducked"
    else:
        label = "bgm"
    return (
        source + ";" + music + f";[src][{label}]amix=inputs=2:duration=first:"
        "dropout_transition=0:normalize=0,alimiter=limit=0.95:level=false:"
        f"latency=true,atrim=duration={duration}[{output}]"
    )


async def _verify_music(music: MusicTrack, context: CancellationContext) -> None:
    receipt = music.path.parent / "receipt.json"
    if (
        str(music.path).startswith("\\\\")
        or ":" in music.path.name
        or music.path.name not in {"audio" + suffix for suffix in _FORMATS}
        or music.path.parent.name != music.track_id
    ):
        raise ValueError("Invalid local registered music path.")
    if any(is_link(path) for path in (music.path, receipt, *music.path.parents)):
        raise ValueError("Music paths must not contain links.")
    if await hash_source(music.path, context) != music.sha256:
        raise ValueError("Music media hash mismatch.")
    if await hash_source(receipt, context) != music.receipt_sha256:
        raise ValueError("Music receipt hash mismatch.")


def _presentation_limitations(
    watermark: str | None, presentation: PresentationOptions, *, timed_layers: bool
) -> list[str]:
    overlays: list[str] = []
    if presentation.badge_text is not None:
        overlays.append("static corner badge overlay")
    if watermark is not None:
        overlays.append("plan watermark overlay")
    if timed_layers:
        overlays.append("timed text/image overlays")
    overlay_line = "no overlays" if not overlays else " and ".join(overlays)
    lines = [
        "hard cuts and linear crossfades",
        "letterbox",
        overlay_line,
        "burn uses centisecond timing and visible fullwidth ASS control characters",
    ]
    if presentation.safe_area_margin_percent > 0:
        lines.insert(2, "safe-area center crop then scale")
    return lines


def _verify_output_audio(
    streams: Sequence[dict[str, str | int]], expected: Fraction
) -> dict[str, str | int]:
    tracks = [s for s in streams if s.get("codec_type") == "audio"]
    if len(tracks) != 1:
        raise ValueError("Rendered audio must contain exactly one track.")
    audio = tracks[0]
    try:
        if (
            audio["codec_name"] != "aac"
            or audio["profile"] != "LC"
            or int(audio["sample_rate"]) != 48000
            or int(audio["channels"]) != 2
        ):
            raise ValueError("Expected 48 kHz stereo AAC-LC.")
        clock = Fraction(audio["time_base"])
        start = int(audio["start_pts"]) * clock
        duration = int(audio["duration_ts"]) * clock
        decoded_frames = int(audio["nb_read_frames"])
        if clock <= 0 or start != 0 or Fraction(audio["start_time"]) != 0:
            raise ValueError("Audio clock must start at zero.")
        # MP4 may truncate the last decoded AAC-LC frame with an edit list.
        # Check both declared duration and decoded coverage against the edit, not
        # just that an audio stream exists and decodes without an error.
        block = Fraction(1024, 48000)
        if (
            decoded_frames < 1
            or duration <= 0
            or abs(duration - expected) > block
            or abs(decoded_frames * block - expected) > block
        ):
            raise ValueError("Audio length differs from the edit by more than one AAC frame.")
    except (KeyError, TypeError, ValueError, ZeroDivisionError) as exc:
        raise ValueError(f"Rendered audio does not match the output contract: {exc}") from exc
    return audio


class FfmpegCreationRenderer:
    def __init__(
        self,
        repository: Path,
        *,
        progress: Callable[[str, int, int], None] | None = None,
        highlight_witnesses: Callable[[str], Awaitable[dict[int, tuple[str, int]]]] | None = None,
    ) -> None:
        self.bin = repository.resolve() / ".tools/ffmpeg/bin"
        self._progress = progress
        self._highlight_witnesses = highlight_witnesses

    def _report(self, stage: str, completed: int, total: int) -> None:
        if self._progress is not None:
            try:
                self._progress(stage, completed, total)
            except Exception:
                # Observation must never change the FFmpeg outcome or its receipt.
                self._progress = None
                logging.getLogger(__name__).warning("Render progress observer unavailable.")

    async def render(
        self,
        plan: RenderPlan,
        output: Path,
        protected: tuple[Path, ...],
        context: CancellationContext,
        width: int = 1280,
        height: int = 720,
        creation_digest: str = "",
        cues: tuple[SubtitleCue, ...] = (),
        subtitle_mode: str = "none",
        audio_mix: AudioMix | None = None,
        music: MusicTrack | None = None,
        narration: NarrationSelection | None = None,
        narration_artifact: NarrationArtifact | None = None,
        watermark: str | None = None,
        presentation: PresentationOptions | None = None,
        overlays: CreationOverlays | None = None,
        burn_cues: tuple[SubtitleCue, ...] | None = None,
    ) -> dict[str, object]:
        overlays = (
            CreationOverlays.from_json(overlays.to_json()) if overlays else CreationOverlays(())
        )
        overlays.validate_duration(plan.frames)
        overlay_library = OverlayAssetLibrary(self.bin.parent.parent.parent)
        overlay_assets = resolve_overlay_assets(overlay_library, overlays)
        protected = (*protected, *(asset.path.parent for asset in overlay_assets))
        mix = audio_mix if audio_mix is not None else AudioMix()
        # Re-parse even constructed dataclasses, so bool/non-finite gains fail closed.
        mix = AudioMix.from_json(mix.to_json())
        effect = None
        if mix.effect:
            if mix.effect.start_frame >= plan.frames:
                raise ValueError("音效起点已超出成片。")
            effect = MusicLibrary(self.bin.parent.parent.parent).resolve(
                mix.effect.track_id, mix.effect.track_receipt_sha256
            )
            await _verify_music(effect, context)
            protected = (*protected, effect.path.parent)
        if mix.bgm is not None:
            if music is None or (
                music.track_id != mix.bgm.track_id
                or music.receipt_sha256 != mix.bgm.track_receipt_sha256
            ):
                raise ValueError("Music selection identity mismatch.")
            await _verify_music(music, context)
            protected = (*protected, music.path.parent)
        elif music is not None:
            raise ValueError("Music supplied without a BGM selection.")
        if (narration is None) != (narration_artifact is None):
            raise ValueError("Narration selection and verified asset must be supplied together.")
        if narration is not None and narration_artifact is not None:
            narration = NarrationSelection.from_json(narration.to_json())
            narration_artifact = verify_narration(narration, narration_artifact)
            validate_narration_fit(
                narration,
                narration_artifact.sample_count,
                narration_artifact.sample_rate,
                plan.frames,
                plan.fps,
            )
            protected = (*protected, narration_artifact.directory)
        for clip in plan.clips:
            reject_editing_proxy_source(clip.asset.source_path)
        if subtitle_mode not in ("none", "sidecar", "burn"):
            raise ValueError("Unknown subtitle mode.")
        subtitle_text = serialize_srt(cues) if subtitle_mode != "none" else ""
        saved_cues = quantize_srt(cues) if subtitle_mode != "none" else ()
        burned = (
            quantize_srt(burn_cues)
            if subtitle_mode == "burn" and burn_cues is not None
            else saved_cues
        )
        output_clock = (plan.fps, plan.frames)
        burn_layout = tuple(burn_events(burned, output_clock)) if subtitle_mode == "burn" else ()
        burned_count = len(burn_layout)
        if any(cue.end > Fraction(plan.frames, plan.fps) for cue in (*saved_cues, *burned)):
            raise ValueError("Subtitle extends beyond render output.")
        if any(
            type(value) is not int or not 16 <= value <= 3840 or value % 2
            for value in (width, height)
        ):
            raise ValueError("Render dimensions must be even integers in 16..3840.")
        for item, overlay_asset in zip(overlays.items, overlay_assets, strict=True):
            overlay_pixel_geometry(item, width, height, overlay_asset.width, overlay_asset.height)
        if presentation is None:
            presentation = PresentationOptions()
        else:
            presentation = PresentationOptions.from_json(presentation.to_json())
        if not burned_count:
            # A style only exists in the video when subtitles were burned; never claim it otherwise.
            presentation = presentation.without_subtitle_look()
        target = resolve_existing(output)
        if is_link(output) or any(
            target == resolve_existing(path) or target.is_relative_to(resolve_existing(path))
            for path in protected
        ):
            raise ValueError("Render output must be outside all input paths.")
        context.check_cancelled()
        target.mkdir(parents=True, exist_ok=False)
        subtitle_path = target / "subtitles.srt"
        ass_path = target / "subtitles.ass"
        watermark_path = target / "watermark.ass"
        badge_path = target / "badge.ass"
        # The final fps filter needs an EOF frame beyond the last presentation
        # instant; cap by frames after padding, rather than stopping the muxer early.
        # One tick per frame: N/FRAME_RATE/TB can round down to the preceding PTS.
        frame_clock = f"settb=expr=1/{plan.fps},setpts=N"
        video_filter = (
            f"tpad=stop_mode=clone:stop_duration=1,fps={plan.fps},"
            f"trim=end_frame={plan.frames},{frame_clock}"
        )
        crop = safe_area_crop_filter(width, height, presentation.safe_area_margin_percent)
        if crop:
            video_filter += f",{crop}"
        overlay_prefix = video_filter
        if subtitle_mode != "none":
            with subtitle_path.open("x", encoding="utf-8", newline="\n") as handle:
                handle.write(subtitle_text)
        ass_sha = None
        if burned_count:
            ass_data = _burn_ass(
                burned,
                width,
                height,
                presentation.subtitle_style,
                font=presentation.subtitle_font,
                color=presentation.subtitle_color,
                layout=burn_layout,
            ).encode("utf-8")
            ass_sha = hashlib.sha256(ass_data).hexdigest()
            with ass_path.open("xb") as handle:
                handle.write(ass_data)
            del ass_data
            video_filter += f",ass=filename={_filter_path(ass_path)}"
        if presentation.badge_text is not None:
            badge_path.write_text(
                _badge_ass(
                    presentation.badge_text,
                    presentation.badge_corner,
                    width,
                    height,
                    Fraction(plan.frames, plan.fps),
                ),
                encoding="utf-8",
            )
            video_filter += f",ass=filename={_filter_path(badge_path)}"
        if watermark is not None:
            watermark_path.write_text(
                _watermark_ass(watermark, width, height, Fraction(plan.frames, plan.fps)),
                encoding="utf-8",
            )
            video_filter += f",ass=filename={_filter_path(watermark_path)}"
        ffmpeg = str(self.bin / "ffmpeg.exe")
        requested_witnesses = (
            {}
            if self._highlight_witnesses is None
            else await self._highlight_witnesses(creation_digest)
        )
        trace_supported = False
        if requested_witnesses and not (any(plan.transition_frames) or overlays.items or crop):
            help_text = await run_media_process([ffmpeg, "-hide_banner", "-h", "full"], context)
            trace_supported = b"-stats_enc_pre_fmt" in help_text.stdout
        witness_results = []
        parts: list[Path] = []
        try:
            self._report("clips", 0, len(plan.clips))
            for index, clip in enumerate(plan.clips):
                part = target / f"part-{index:06d}.nut"
                part_limit = render_output_limit(part, clip.output_frames, plan.fps, width, height)
                witness = requested_witnesses.get(index)
                trace = target / f"highlight-trace-{index:06d}.txt"
                trace_args = (
                    ["-stats_enc_pre:v", str(trace), "-stats_enc_pre_fmt:v", "{n} {ptsi} {tbi}"]
                    if witness is not None and trace_supported
                    else []
                )
                await run_media_process(
                    [
                        ffmpeg,
                        "-hide_banner",
                        "-v",
                        "error",
                        "-nostdin",
                        "-n",
                        "-protocol_whitelist",
                        "file,pipe",
                        "-copyts",
                        "-i",
                        str(clip.asset.source_path),
                        "-filter_complex",
                        clip_filter(clip, plan.fps, width, height),
                        "-map",
                        "[v]",
                        "-map",
                        "[a]",
                        "-c:v",
                        "ffv1",
                        "-c:a",
                        "pcm_s16le",
                        "-fs",
                        str(part_limit.max_bytes),
                        *trace_args,
                        str(part),
                    ],
                    context,
                    output_limit=part_limit,
                )
                if witness is not None:
                    evidence_id, source_us = witness
                    status, local_frame = (
                        _trace_highlight_frame(trace, clip, source_us)
                        if trace_args
                        else ("unknown", None)
                    )
                    trace.unlink(missing_ok=True)
                    witness_results.append(
                        {
                            "clipIndex": index,
                            "evidenceId": evidence_id,
                            "sourceUs": source_us,
                            "status": status,
                            "outputFrame": None
                            if local_frame is None
                            else plan.start_frames[index] + local_frame,
                        }
                    )
                parts.append(part)
                self._report("clips", len(parts), len(plan.clips))
            self._report("encoding", len(parts), len(plan.clips))
            # Hard cuts use the normal concat manifest. Only contiguous overlapping
            # clips need a lossless join, never an intermediate of the entire film.
            joined_parts: list[Path] = []
            entries = []
            start = 0
            while start < len(parts):
                stop = start + 1
                while stop < len(parts) and plan.transition_frames and plan.transition_frames[stop]:
                    stop += 1
                source = parts[start]
                frames = plan.clips[start].output_frames
                if stop > start + 1:
                    group = RenderPlan(
                        plan.clips[start:stop],
                        plan.fps,
                        (0, *plan.transition_frames[start + 1 : stop]),
                        ("cut", *plan.transition_types[start + 1 : stop])
                        if plan.transition_types
                        else (),
                    )
                    source, retained = await compose_transitions(
                        ffmpeg,
                        group,
                        parts[start:stop],
                        context,
                        width,
                        height,
                        consume_parts=True,
                        first_index=start,
                    )
                    joined_parts.extend(retained)
                    frames = group.frames
                entries.append(f"file '{source.name}'\nduration {frames / plan.fps:.12f}\n")
                start = stop
            manifest = target / "parts.txt"
            manifest.write_text("".join(entries), encoding="utf-8")
            input_args = ["-f", "concat", "-safe", "1", "-i", str(manifest)]
            if len(entries) == 1 and joined_parts:
                input_args = ["-i", str(source)]
            has_mix = (
                mix.bgm is not None
                or effect is not None
                or mix.source_gain_db != 0
                or bool(mix.source_envelope)
                or narration is not None
            )
            audio_filter = _mix_filter(mix, plan.frames, plan.fps, "bed" if narration else "mixed")
            if narration is not None:
                audio_filter += ";" + narration_filter(
                    narration, plan.frames, plan.fps, 2 if music is not None else 1
                )
            next_input = 1 + int(music is not None) + int(narration_artifact is not None)
            mix_label = "mixed"
            effect_input: list[str] = []
            if effect and mix.effect:
                effect_input = [
                    "-protocol_whitelist",
                    "file",
                    "-f",
                    _FORMATS[effect.path.suffix],
                    "-i",
                    str(effect.path),
                ]
                delay = round(Fraction(mix.effect.start_frame * 48000, plan.fps))
                audio_filter += (
                    f";[{next_input}:a:0]aresample=48000,aformat=channel_layouts=stereo,"
                    f"asetpts=N/SR/TB,volume={mix.effect.gain_db}dB,adelay={delay}S:all=1[fx]"
                    ";[mixed][fx]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,"
                    "alimiter=limit=0.95:level=false:latency=true[withfx]"
                )
                mix_label = "withfx"
                next_input += 1
            overlay_inputs: list[str] = []
            video_graph = ""
            if overlays.items:
                overlay_inputs, video_graph = overlay_filters(
                    overlays,
                    overlay_assets,
                    next_input,
                    plan.frames,
                    plan.fps,
                    width,
                    height,
                    overlay_prefix,
                    video_filter[len(overlay_prefix) :],
                )
            # The latency-compensated limiters can leave gaps between final frame PTS.
            # Stamp this already-mixed PCM in sample order without resampling or padding it.
            audio_graph = audio_filter + f";[{mix_label}]asettb=1/48000,asetpts=N[encode-audio]"
            graph = ";".join(part for part in (audio_graph if has_mix else "", video_graph) if part)
            try:
                pending = target / "render.partial.mp4"
                final_limit = render_output_limit(pending, plan.frames, plan.fps, width, height)
                await run_media_process(
                    [
                        ffmpeg,
                        "-hide_banner",
                        "-v",
                        "error",
                        "-nostdin",
                        "-n",
                        "-protocol_whitelist",
                        "file,pipe",
                        *input_args,
                        *(
                            [
                                "-protocol_whitelist",
                                "file",
                                "-f",
                                _FORMATS[music.path.suffix],
                                "-stream_loop",
                                "-1",
                                "-i",
                                str(music.path),
                            ]
                            if music is not None
                            else []
                        ),
                        *(
                            [
                                "-protocol_whitelist",
                                "file",
                                "-f",
                                "wav",
                                "-i",
                                str(narration_artifact.wav_path),
                            ]
                            if narration_artifact is not None
                            else []
                        ),
                        *effect_input,
                        *overlay_inputs,
                        *(["-filter_complex_threads", "1"] if overlays.items else []),
                        *(["-filter_complex", graph] if graph else []),
                        "-map",
                        "[overlay-video]" if overlays.items else "0:v:0",
                        "-map",
                        "[encode-audio]" if has_mix else "0:a:0",
                        *([] if overlays.items else ["-vf", video_filter]),
                        "-r",
                        str(plan.fps),
                        "-fps_mode",
                        "cfr",
                        "-c:v",
                        "libx264",
                        "-preset",
                        "fast",
                        "-crf",
                        "18",
                        "-pix_fmt",
                        "yuv420p",
                        "-c:a",
                        "aac",
                        "-ar",
                        "48000",
                        "-movflags",
                        "+faststart",
                        "-fs",
                        str(final_limit.max_bytes),
                        str(pending),
                    ],
                    context,
                    output_limit=final_limit,
                )
                self._report("verifying", len(parts), len(plan.clips))
                probed = await run_media_process(
                    [
                        str(self.bin / "ffprobe.exe"),
                        "-v",
                        "error",
                        "-count_frames",
                        "-show_streams",
                        "-of",
                        "json",
                        str(pending),
                    ],
                    context,
                )
                streams = json.loads(probed.stdout)["streams"]
                video = next(stream for stream in streams if stream["codec_type"] == "video")
                expected = Fraction(plan.frames, plan.fps)
                audio = _verify_output_audio(streams, expected)
                actual = int(video["duration_ts"]) * Fraction(video["time_base"])
                if int(video["nb_read_frames"]) != plan.frames or abs(actual - expected) > Fraction(
                    1, plan.fps
                ):
                    raise ValueError(
                        "Rendered frame count or duration differs from the editing decision."
                    )
                await run_media_process(
                    [
                        ffmpeg,
                        "-v",
                        "error",
                        "-xerror",
                        "-nostdin",
                        "-i",
                        str(pending),
                        "-f",
                        "null",
                        "-",
                    ],
                    context,
                )
                for asset in {
                    (resolve_existing(clip.asset.source_path), clip.asset.sha256): clip.asset
                    for clip in plan.clips
                }.values():
                    if await hash_source(asset.source_path, context) != asset.sha256:
                        raise ValueError("Source changed during rendering.")
                if effect:
                    await _verify_music(effect, context)
                if music is not None:
                    await _verify_music(music, context)
                if narration is not None and narration_artifact is not None:
                    verify_narration(narration, narration_artifact)
                resolve_overlay_assets(overlay_library, overlays)
                context.check_cancelled()
                # Archive the exact subtitle filter input, not a reconstruction from the SRT.
                # Word timings and line placement can differ. Badge/watermark stay transient.
                if ass_sha is not None and await hash_source(ass_path, context) != ass_sha:
                    raise ValueError("Subtitle style changed during rendering.")
                final = target / "video.mp4"
                pending.rename(final)
                digest = await hash_source(final, context)
                files = {"video.mp4": digest}
                if ass_sha is not None:
                    ass_path.rename(target / "captions.ass")
                    files["captions.ass"] = ass_sha
                if subtitle_mode != "none":
                    files["subtitles.srt"] = await hash_source(subtitle_path, context)
                if narration_artifact is not None:
                    text_path = target / "narration.txt"
                    with text_path.open("xb") as handle:
                        handle.write(narration_artifact.text_path.read_bytes())
                    files["narration.txt"] = await hash_source(text_path, context)
                    if files["narration.txt"] != narration_artifact.text_sha256:
                        raise ValueError("Narration text changed during rendering.")
                result: dict[str, object] = {
                    "schemaVersion": "creation-render-receipt-v1",
                    "status": "completed",
                    "creationReceiptSha256": creation_digest,
                    "files": files,
                    "subtitles": {
                        "mode": subtitle_mode,
                        "cueCount": len(saved_cues),
                        **(
                            {"burnedCueCount": burned_count}
                            if subtitle_mode == "burn" and burned_count != len(saved_cues)
                            else {}
                        ),
                    },
                    "watermark": watermark,
                    "frames": plan.frames,
                    "fpsNumerator": plan.fps,
                    "fpsDenominator": 1,
                    "width": width,
                    "height": height,
                    "videoDuration": str(actual),
                    "audioStartSeconds": audio.get("start_time"),
                    "audioMix": mix.to_json(),
                    "music": None if music is None else music.public(),
                    **({"effect": effect.public()} if effect else {}),
                    "mixPolicy": {
                        "version": "creation-audio-mix-v1",
                        "sampleRate": 48000,
                        "channels": 2,
                        "musicClock": "output-from-zero-loop-trim" if music else "none",
                        "ducking": mix.ducking if music else "off",
                        "duckingDetector": "raw-source-rms"
                        if music and mix.ducking == "source-v1"
                        else "none",
                        "compressor": {
                            "threshold": 0.015,
                            "ratio": 12,
                            "attackMs": 10,
                            "releaseMs": 200,
                        }
                        if music and mix.ducking == "source-v1"
                        else None,
                        "normalize": False,
                        "limiter": "0.95-level-false-latency-compensated"
                        if music or effect
                        else "none",
                        **({"effectClock": "output-start-frame-once-trim"} if effect else {}),
                    },
                    "audioPolicy": "source-clock-resample-or-silence-48000-stereo",
                    "limitations": _presentation_limitations(
                        watermark, presentation, timed_layers=bool(overlays.items)
                    ),
                }
                if witness_results:
                    result["highlightFrameWitnesses"] = witness_results
                presentation_receipt = presentation.receipt()
                if overlays.items:
                    result["overlays"] = overlays.to_json()
                if presentation_receipt is not None:
                    result["presentation"] = presentation_receipt
                if any(clip.speed != 1 for clip in plan.clips):
                    result["speedPolicy"] = {
                        "version": "clip-speed-v1",
                        "audio": "source-clock-pad-atempo-pitch-preserving-output-trim",
                        "musicClock": "output-unchanged",
                        "clips": [
                            {
                                "numerator": clip.speed.numerator,
                                "denominator": clip.speed.denominator,
                            }
                            for clip in plan.clips
                        ],
                    }
                # Remove the retained temporary files after validation, before completion.
                for part in [*parts, *joined_parts]:
                    part.unlink(missing_ok=True)
                manifest.unlink()
                if ass_path.exists():
                    ass_path.unlink()
                watermark_path.unlink(missing_ok=True)
                badge_path.unlink(missing_ok=True)
                context.check_cancelled()
                if narration is not None and narration_artifact is not None:
                    result["narration"] = narration_receipt(narration, narration_artifact, plan.fps)
                with (target / "receipt.partial.json").open("x", encoding="utf-8") as handle:
                    json.dump(result, handle, ensure_ascii=False, indent=2)
                context.check_cancelled()
                (target / "receipt.partial.json").rename(target / "receipt.json")
                return {"output": str(target), "video": str(final), **result}
            finally:
                for part in joined_parts:
                    try_reclaim_join(part)
        finally:
            # Every name is generated in this exclusive output directory, including
            # a part whose process failed before it could be appended to parts.
            for index in range(len(plan.clips)):
                (target / f"part-{index:06d}.nut").unlink(missing_ok=True)
                if index in requested_witnesses:
                    (target / f"highlight-trace-{index:06d}.txt").unlink(missing_ok=True)
                if index:
                    try_reclaim_join(target / f"join-{index:06d}.nut")
            (target / "parts.txt").unlink(missing_ok=True)
            (target / "render.partial.mp4").unlink(missing_ok=True)
            ass_path.unlink(missing_ok=True)
            watermark_path.unlink(missing_ok=True)
            badge_path.unlink(missing_ok=True)
