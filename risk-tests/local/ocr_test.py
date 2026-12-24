"""Usage: python ocr_test.py rapidocr|tesseract [pages per level]"""
import os
import re
import statistics as st
import sys
import time
import psutil
from samples import dataset


def reader(engine):
    if engine == "rapidocr":
        from rapidocr import RapidOCR
        # One thread per core. More threads than cores makes it many times slower.
        threads = len(os.sched_getaffinity(0))
        ocr = RapidOCR(params={"EngineConfig.onnxruntime.intra_op_num_threads": threads,
                               "EngineConfig.onnxruntime.inter_op_num_threads": 1})
        return lambda img: " ".join(ocr(img).txts or ())
    import pytesseract
    return lambda img: pytesseract.image_to_string(img)


def norm(text):
    return re.sub(r"[^A-Z0-9/]", "", text.upper())


engine = sys.argv[1]
start = time.perf_counter()
read = reader(engine)
print(f"engine={engine} load={time.perf_counter() - start:.1f}s")
times, hits = {}, {}
for level, values, img in dataset(int(sys.argv[2]) if len(sys.argv) > 2 else 5):
    t = time.perf_counter()
    text = norm(read(img))
    times.setdefault(level, []).append(time.perf_counter() - t)
    for key, value in values.items():
        hits.setdefault(level, []).append(norm(value) in text)
for level in times:
    print(f"{level:7} median={st.median(times[level]):.2f}s max={max(times[level]):.2f}s "
          f"fields={sum(hits[level])}/{len(hits[level])}")
print(f"resident memory={psutil.Process().memory_info().rss / 2**20:.0f} MB")
