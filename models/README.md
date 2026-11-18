# models

`face_detection_yunet_2023mar.onnx` - YuNet face detector (232 KB), from OpenCV Zoo
(https://github.com/opencv/opencv_zoo, models/face_detection_yunet, MIT license).
Runs fully offline through OpenCV's `FaceDetectorYN`. Detects faces only (not bodies).

Integrity: `SHA256SUMS` pins the hash (recorded when first downloaded; upstream publishes no signature). The app refuses to load the
model if the hash does not match, and then reports "faces: unavailable" instead of silently skipping detection.
