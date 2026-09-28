import os
import subprocess
import logging

logger = logging.getLogger(__name__)

def compress_and_optimize_video(input_path: str) -> bool:
    """
    Compresses an MP4 video using H.264 / AAC and optimizes it for progressive 
    web streaming by placing the 'moov' atom at the beginning (+faststart).
    """
    temp_output_path = f"{input_path}.tmp.mp4"
    
    cmd = [
        "ffmpeg",
        "-y",                             # Overwrite without asking
        "-i", input_path,                 # Input file
        "-vcodec", "libx264",             # H.264 video codec
        "-crf", "26",                     # Constant Rate Factor (23-28 is ideal balance)
        "-preset", "faster",              # Fast encoding speed
        "-acodec", "aac",                 # AAC audio codec
        "-b:a", "128k",                   # Audio bitrate
        "-movflags", "+faststart",        # Crucial for progressive streaming!
        temp_output_path
    ]

    try:
        result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
        # Replace original uncompressed file with the optimized one
        os.replace(temp_output_path, input_path)
        logger.info(f"Successfully compressed and web-optimized video: {input_path}")
        return True
    except (subprocess.CalledProcessError, FileNotFoundError) as e:
        logger.error(f"FFmpeg compression failed for {input_path}: {e}")
        if os.path.exists(temp_output_path):
            os.remove(temp_output_path)
        return False