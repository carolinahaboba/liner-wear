"""Background jobs (measurements, rebuilds) with a log the web page can poll."""
import itertools
import threading
import time
import traceback

_ids = itertools.count(1)
JOBS = {}
_lock = threading.Lock()
_rebuild_pending = {}


class Job:
    def __init__(self, kind, label):
        self.id = f"j{next(_ids)}"
        self.kind, self.label = kind, label
        self.status, self.lines, self.result, self.error = "running", [], None, None
        self.started = time.time()

    def log(self, msg):
        self.lines.append(f"{time.strftime('%H:%M:%S')}  {msg}")
        self.lines = self.lines[-400:]

    def as_dict(self):
        return dict(id=self.id, kind=self.kind, label=self.label, status=self.status, log=self.lines[-60:],
                    result=self.result, error=self.error, seconds=round(time.time() - self.started))


def submit(kind, label, fn, *args, then=None, **kw):
    job = Job(kind, label)
    with _lock:
        JOBS[job.id] = job
        for old in [j for j in JOBS.values() if j.status != "running"][:-100]:
            JOBS.pop(old.id, None)

    def run():
        try:
            job.result = fn(*args, log=job.log, **kw)
            job.status = "done"
            if then:
                then(job)
        except Exception as e:  # report to the page
            job.error = f"{type(e).__name__}: {e}"
            job.log("ERROR " + job.error)
            job.log(traceback.format_exc(limit=3))
            job.status = "failed"

    threading.Thread(target=run, daemon=True).start()
    return job


def running(kind=None, label=None):
    return [j for j in JOBS.values() if j.status == "running"
            and (kind is None or j.kind == kind) and (label is None or j.label == label)]


def request_rebuild(implant, design, fn, mode="auto"):
    """Start a rebuild, or, if one is running for this design, run one more after it."""
    key = (implant, design)
    label = f"{implant}/{design}"
    if running("rebuild", label):
        _rebuild_pending[key] = mode
        return running("rebuild", label)[0]

    def then(job):
        nxt = _rebuild_pending.pop(key, None)
        if nxt:
            request_rebuild(implant, design, fn, nxt)

    return submit("rebuild", label, fn, implant, design, mode=mode, then=then)
