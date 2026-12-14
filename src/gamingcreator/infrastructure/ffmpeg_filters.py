"""Shared fragments for local FFmpeg filter expressions."""

from pathlib import Path


def filter_path(path: Path) -> str:
    value = path.as_posix()
    value = value.replace("\\", "\\\\").replace("'", "\\'").replace(":", "\\:")
    return "".join("\\" + char if char in "\\'[],;" else char for char in value)


def paired_ducking_inputs(bed: str, key: str, prefix: str) -> str:
    """Synchronize two internal audio chains by sample, not by packet arrival."""
    # FFmpeg 7 sidechaincompress may stop at one input's EOF with the other
    # still queued. Matching packet sizes alone does not prevent this. With
    # identical stereo layouts amerge appends in input order. pan copies
    # channels back out in lockstep, without adding silence or mixing gains.
    stereo = "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo"
    return (
        f"{bed}{stereo}[{prefix}a];{key}{stereo}[{prefix}b];"
        f"[{prefix}a][{prefix}b]amerge=inputs=2,asplit=2[{prefix}left][{prefix}right];"
        f"[{prefix}left]pan=stereo|c0=c0|c1=c1[{prefix}bed];"
        f"[{prefix}right]pan=stereo|c0=c2|c1=c3[{prefix}key]"
    )
