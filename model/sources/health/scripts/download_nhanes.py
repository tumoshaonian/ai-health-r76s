from __future__ import annotations

import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT_JSON = ROOT / "reports" / "nhanes_download_manifest.json"
REPORT_MD = ROOT / "reports" / "nhanes_download_report.md"
DATA_ROOT = ROOT / "data" / "raw" / "nhanes"
CYCLES = {
    "2015-2016": {"year": "2015", "suffix": "I"},
    "2017-2018": {"year": "2017", "suffix": "J"},
}
COMPONENT_BASES = [
    "DEMO",
    "BMX",
    "BPX",
    "GHB",
    "GLU",
    "BIOPRO",
    "TCHOL",
    "HDL",
    "TRIGLY",
    "CBC",
    "DIQ",
    "BPQ",
    "MCQ",
    "SMQ",
    "ALQ",
    "RXQ_RX",
    "PAQ",
    "SLQ",
]
EXTRA_PAGES = {
    DATA_ROOT
    / "NHANES_ANALYTIC_GUIDELINES.html": "https://wwwn.cdc.gov/nchs/NHANES/analyticguidelines.aspx",
}
DATA_USER_AGREEMENT_URL = "https://www.cdc.gov/nchs/policy/data-user-agreement.html"
USER_AGENT = "family-health-risk-model/0.1 (NHANES engineering baseline)"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fetch(url: str, destination: Path, attempts: int = 5) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp = destination.with_suffix(destination.suffix + ".part")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Connection": "close"})
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(request, timeout=120) as response, temp.open("wb") as out:
                if response.status != 200:
                    raise RuntimeError(f"HTTP {response.status}: {url}")
                while chunk := response.read(1024 * 1024):
                    out.write(chunk)
            os.replace(temp, destination)
            return
        except (OSError, RuntimeError, urllib.error.URLError) as exc:
            last_error = exc
            if attempt == attempts:
                break
            delay = min(2**attempt, 16)
            print(f"RETRY {attempt}/{attempts} in {delay}s: {exc}", flush=True)
            time.sleep(delay)
    raise RuntimeError(f"下载失败（{attempts} 次尝试）: {url}: {last_error}") from last_error


def main() -> int:
    if any("charls" in arg.casefold() for arg in sys.argv):
        raise SystemExit("永久排除的数据源不能作为参数")
    DATA_ROOT.mkdir(parents=True, exist_ok=True)
    previous: dict[str, str] = {}
    if REPORT_JSON.is_file():
        old = json.loads(REPORT_JSON.read_text(encoding="utf-8"))
        previous = {item["relative_path"]: item["sha256"] for item in old.get("files", [])}

    targets: list[tuple[str, Path, str]] = []
    for cycle, cycle_spec in CYCLES.items():
        year = cycle_spec["year"]
        suffix = cycle_spec["suffix"]
        base_url = f"https://wwwn.cdc.gov/Nchs/Data/Nhanes/Public/{year}/DataFiles"
        destination_root = DATA_ROOT / cycle
        for component_base in COMPONENT_BASES:
            component = f"{component_base}_{suffix}"
            for extension, kind in [(".XPT", "data"), (".htm", "codebook")]:
                targets.append(
                    (
                        f"{base_url}/{component}{extension}",
                        destination_root / f"{component}{extension}",
                        kind,
                    )
                )
    for destination, url in EXTRA_PAGES.items():
        targets.append((url, destination, "terms_or_guideline"))

    records = []
    for url, destination, kind in targets:
        relative = destination.relative_to(ROOT).as_posix()
        if destination.is_file():
            current = sha256(destination)
            if relative in previous and current != previous[relative]:
                raise RuntimeError(f"已有原始文件 hash 与历史清单不符: {relative}")
        else:
            print(f"DOWNLOAD {url}", flush=True)
            fetch(url, destination)
            current = sha256(destination)
        destination.chmod(0o444)
        records.append(
            {
                "component": destination.stem,
                "cycle": (
                    destination.parent.name if destination.parent.parent == DATA_ROOT else "all"
                ),
                "kind": kind,
                "url": url,
                "relative_path": relative,
                "bytes": destination.stat().st_size,
                "sha256": current,
            }
        )

    payload = {
        "dataset": "NHANES",
        "cycles": list(CYCLES),
        "population": "United States",
        "scope": "engineering_baseline_only",
        "accessed_at_utc": datetime.now(UTC).isoformat(),
        "source": "CDC/NCHS official public-use files",
        "data_user_agreement": "NCHS public-use data only for statistical analysis/reporting; no re-identification.",
        "data_user_agreement_url": DATA_USER_AGREEMENT_URL,
        "files": records,
    }
    REPORT_JSON.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    lines = [
        "# NHANES 工程基线 / 美国人群公共数据 / 非中国上线最终模型：下载报告",
        "",
        f"- 周期：{', '.join(CYCLES)}",
        f"- 访问时间（UTC）：{payload['accessed_at_utc']}",
        "- 来源：CDC/NCHS 官方 public-use 数据和 codebook。",
        "- 用途：仅用于统计分析/报告与工程链路验证；禁止重识别。",
        f"- NCHS Data User Agreement：{DATA_USER_AGREEMENT_URL}",
        "- 限制：不构成中国人群性能证据，不是产品正式训练数据。",
        "",
        "| 文件 | 类型 | 字节 | SHA256 | 官方 URL |",
        "|---|---:|---:|---|---|",
    ]
    for item in records:
        lines.append(
            f"| `{item['relative_path']}` | {item['kind']} | {item['bytes']} | "
            f"`{item['sha256']}` | {item['url']} |"
        )
    lines.extend(
        [
            "",
            "本结果仅用于健康管理和风险筛查参考，不构成医疗诊断，不能替代医生。",
        ]
    )
    REPORT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"WROTE {REPORT_JSON.relative_to(ROOT)} and {REPORT_MD.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
