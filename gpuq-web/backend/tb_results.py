"""Read TensorBoard scalars using TensorBoard's run and restart semantics."""
from concurrent.futures import ThreadPoolExecutor
import math
from pathlib import Path
from types import SimpleNamespace

from tensorboard.backend.event_processing.event_accumulator import EventAccumulator
from tensorboard.util.tensor_util import make_ndarray
from tensorboard.compat.proto import types_pb2

NUMERIC_TYPES = {getattr(types_pb2, "DT_"+name) for name in
                 ("HALF","FLOAT","DOUBLE","INT8","INT16","INT32","INT64","UINT8","UINT16","UINT32","UINT64")}


def accumulator(path):
    return EventAccumulator(str(path), size_guidance={"scalars": 5000, "tensors": 5000,
                                                      "images": 1, "audio": 1, "histograms": 1})


def read_scalars(reader):
    reader.Reload()
    tags = reader.Tags()
    series = {}
    for tag in tags["scalars"]:
        series[tag] = {e.step: e.value for e in reader.Scalars(tag) if math.isfinite(e.value)}
    for tag in tags["tensors"]:
        points = {}
        for event in reader.Tensors(tag):
            tensor = event.tensor_proto
            if tensor.dtype not in NUMERIC_TYPES or any(dim.size != 1 for dim in tensor.tensor_shape.dim):
                continue
            array = make_ndarray(tensor)
            if array.size == 1 and array.dtype.kind in "iuf" and math.isfinite(float(array.item())):
                points[event.step] = float(array.item())
        if points:
            series[tag] = points
    return {tag: [[step, points[step]] for step in sorted(points)] for tag, points in series.items() if points}


def scalar_result(series):
    return {"series": series, "metrics": {tag: points[-1][1] for tag, points in series.items()}}


class AttemptReader:
    def __init__(self, destination):
        self.destination = Path(destination)
        self.readers = {}
        self.future = None
        self.final_scan = False

    def scan(self, transport, server, path):
        root, reset = transport.tensorboard_directory(server, path, self.destination)
        if reset:
            self.readers.clear()
        runs = {f.parent for f in root.rglob("events.out.tfevents.*") if f.is_file() and not f.name.endswith(".profile-empty")}
        series = {}
        for directory in sorted(runs):
            reader = self.readers.get(directory)
            if reader is None:
                reader = self.readers[directory] = accumulator(directory)
            prefix = "" if directory == root else directory.relative_to(root).as_posix() + "/"
            for tag, points in read_scalars(reader).items():
                series[prefix + tag] = points
        return scalar_result(series)


class TensorBoardMonitor:
    """I/O and protobuf decoding run off the scheduler thread, once per attempt."""
    def __init__(self):
        self.pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="gpuq-events")
        self.attempts = {}

    def poll(self, key, transport, server, path, destination, final):
        reader = self.attempts.get(key)
        if reader is None:
            reader = self.attempts[key] = AttemptReader(destination)
        result = None
        if reader.future is not None:
            if not reader.future.done():
                return None, False
            future, reader.future = reader.future, None
            try:
                result = future.result()
            except Exception as exc:
                raise OSError(f"TensorBoard 采集失败：{exc}") from exc
            if reader.final_scan:
                self.discard(key)
                return result, True
        reader.final_scan = final
        reader.future = self.pool.submit(reader.scan, transport, SimpleNamespace(**{c.name: getattr(server, c.name) for c in server.__table__.columns}), path)
        return result, False

    def discard(self, key):
        self.attempts.pop(key, None)
