"""Find and read Parmon PlatformData MonoBehaviours without prior metadata."""

import re
from concurrent.futures import ThreadPoolExecutor

from .io_utils import add_local_preloads, object_path, write
from .unitypy_branch import bundle, group

PATH_KEYS = re.compile(rb"(?:M|MI)_Parmon_[a-zA-Z0-9_-]+\.(?:asset|mat)", re.I)


def platform_scan(cache, index, filters, jobs):
    paths = [path for path, meta in index["files"].items() if meta["behaviour"]]

    def parse(path):
        candidates, raw, errors = {}, {}, []
        try:
            objects = bundle(path).objects
        except Exception as exc:
            return {}, {}, [[path, f"{type(exc).__name__}: {exc}"]]
        seen = set()
        for obj in objects:
            if obj.type.name != "MonoBehaviour":
                continue
            cab = obj.assets_file.name
            if cab not in seen:
                add_local_preloads(obj.assets_file)
                seen.add(cab)
            container = object_path(obj)
            lower = container.lower()
            known = "/platformdata/parmon/" in lower or ("platformdata" in lower and "parmon" in lower)
            if container and not known:
                continue
            if filters and known and group("", container) not in filters:
                continue
            key = f"{obj.path_id}@{cab}"  # Legacy PlatformData key order, unlike assets.
            try:
                blob = obj.get_raw_data()
                names = [match.decode("ascii") for match in PATH_KEYS.findall(blob)]
                if not known and not names:
                    continue
                if filters and not known and not any(group(name, "") in filters for name in names):
                    continue
                candidates[key] = [container, names, path]
                data = obj.read_typetree()
                if data.get("m_DefaultConfig", {}).get("m_Lods"):
                    raw[key] = data
            except Exception as exc:
                errors.append([path, key, f"{type(exc).__name__}: {exc}"])
        return candidates, raw, errors

    candidates, configs, errors = {}, {}, []
    with ThreadPoolExecutor(max_workers=jobs) as workers:
        for start in range(0, len(paths), 512):
            for hits, raw, failures in workers.map(parse, paths[start:start + 512]):
                candidates.update(hits)
                configs.update(raw)
                errors.extend(failures)
    write(cache / "platform_paths.json", candidates)
    write(cache / "platform_errors.json", errors)
    print(f"PlatformData: {len(configs)} configurations, {len(candidates)} candidates, {len(errors)} errors", flush=True)
    return configs, errors
