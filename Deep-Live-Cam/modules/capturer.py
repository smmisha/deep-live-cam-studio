from typing import Any
import cv2


def get_video_frame(video_path: str, frame_number: int = 0) -> Any:
    """Read a specific BGR frame from a video file."""
    capture = cv2.VideoCapture(video_path)
    try:
        if not capture.isOpened():
            return None

        frame_total = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        if frame_total <= 0:
            has_frame, frame = capture.read()
            return frame if has_frame else None

        target_index = 0 if frame_number <= 0 else min(frame_total - 1, frame_number)
        capture.set(cv2.CAP_PROP_POS_FRAMES, target_index)
        has_frame, frame = capture.read()
        return frame if has_frame else None
    finally:
        capture.release()


def get_video_frame_total(video_path: str) -> int:
    capture = cv2.VideoCapture(video_path)
    try:
        return max(0, int(capture.get(cv2.CAP_PROP_FRAME_COUNT)))
    finally:
        capture.release()
