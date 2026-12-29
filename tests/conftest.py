import os
import shutil
import tempfile

_sandbox = tempfile.TemporaryDirectory(
    prefix="goclip-test-", ignore_cleanup_errors=True
)
for key in tuple(os.environ):
    if key.startswith("GOCLIP_") and key != "GOCLIP_FFMPEG":
        os.environ.pop(key)
os.environ.pop("SILICONFLOW_API_KEY", None)
os.environ.update(GOCLIP_LOAD_ENV="0", GOCLIP_DATA_DIR=_sandbox.name)
if not os.environ.get("GOCLIP_FFMPEG") and not shutil.which("ffmpeg"):
    import imageio_ffmpeg

    os.environ["GOCLIP_FFMPEG"] = imageio_ffmpeg.get_ffmpeg_exe()
