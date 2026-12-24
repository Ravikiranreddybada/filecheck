# Same base type as the planned Oracle server: ARM64 Linux.
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr fonts-dejavu-core libgl1 libglib2.0-0 libgles2 libegl1 curl
RUN pip install --no-cache-dir rapidocr onnxruntime opencv-python-headless pillow \
    pillow-heif mediapipe scikit-image pytesseract psutil
RUN curl -fsSL -o /opt/face.tflite https://storage.googleapis.com/mediapipe-models/face_detector/blaze_face_short_range/float16/1/blaze_face_short_range.tflite
WORKDIR /app
COPY *.py ./
