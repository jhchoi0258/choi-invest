from __future__ import annotations

import csv
import json
import os
import subprocess
from datetime import datetime, timedelta
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
STATUS_PATH = DATA_DIR / "scheduler_status.json"
TASK_NAME = "InvestmentDirectionDailyRefresh"


def k(value: str) -> str:
    return value.encode("ascii").decode("unicode_escape")


def save_status(payload: dict) -> None:
    DATA_DIR.mkdir(exist_ok=True)
    STATUS_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def _saved_status() -> dict:
    if not STATUS_PATH.exists():
        return {
            "status": k("\\uc544\\uc9c1 \\ub4f1\\ub85d \\uc804"),
            "updated_at": None,
            "task_name": TASK_NAME,
            "message": "",
        }
    return json.loads(STATUS_PATH.read_text(encoding="utf-8"))


def query_daily_task(force: bool = False) -> dict:
    saved = _saved_status()
    checked_at = saved.get("checked_at")
    if not force and checked_at:
        try:
            if datetime.now() - datetime.fromisoformat(str(checked_at)) < timedelta(minutes=5):
                return saved
        except ValueError:
            pass
    if os.name != "nt":
        return saved
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        result = subprocess.run(
            ["schtasks.exe", "/Query", "/TN", TASK_NAME, "/FO", "CSV", "/V", "/NH"],
            capture_output=True,
            text=True,
            encoding="mbcs",
            errors="replace",
            timeout=15,
            creationflags=creationflags,
        )
        if result.returncode != 0:
            raise RuntimeError((result.stderr or result.stdout).strip() or "작업 조회 실패")
        live = next(csv.reader(result.stdout.splitlines()))
        if len(live) < 7:
            raise RuntimeError("Windows 예약 작업 응답 형식을 해석하지 못했습니다.")
        state_map = {"Ready": "대기", "Running": "실행 중", "Disabled": "사용 안 함", "Queued": "대기열"}
        try:
            last_result = int(str(live[6]).strip(), 0)
        except ValueError:
            last_result = live[6]
        payload = {
            "status": "등록 완료",
            "state": state_map.get(str(live[3]), str(live[3] or "-")),
            "next_run": live[2] or "-",
            "last_run": live[5] or "-",
            "last_result": last_result,
            "task_name": TASK_NAME,
            "time": saved.get("time", "07:30"),
            "message": "Windows 작업 스케줄러의 실제 상태입니다.",
            "checked_at": datetime.now().isoformat(timespec="seconds"),
        }
    except Exception as exc:
        message = str(exc)
        missing = any(word in message.lower() for word in ["cannot find", "찾을 수", "does not exist"])
        had_verified_registration = saved.get("status") == "등록 완료" and bool(saved.get("next_run"))
        if had_verified_registration:
            payload = {
                **saved,
                "status": "등록 완료",
                "message": f"최근 검증된 등록 상태입니다. 현재 권한에서 실시간 재조회 실패: {message[:180]}",
                "checked_at": datetime.now().isoformat(timespec="seconds"),
            }
        else:
            status = "미등록" if missing else "상태 확인 필요"
            payload = {
                **saved,
                "status": status,
                "state": "미등록" if status == "미등록" else "확인 필요",
                "message": "Windows 예약 작업을 찾지 못했습니다." if status == "미등록" else f"실제 상태 확인 실패: {message[:180]}",
                "checked_at": datetime.now().isoformat(timespec="seconds"),
            }
    save_status(payload)
    return payload


def load_status() -> dict:
    return query_daily_task()


def _build_multi_trigger_task_xml(bat_path: Path, times: list[str]) -> str:
    triggers_xml = "\n".join(
        f"""    <CalendarTrigger>
      <StartBoundary>2026-01-01T{slot}:00</StartBoundary>
      <Enabled>true</Enabled>
      <ScheduleByDay>
        <DaysInterval>1</DaysInterval>
      </ScheduleByDay>
    </CalendarTrigger>"""
        for slot in times
    )
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <Triggers>
{triggers_xml}
  </Triggers>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT1H</ExecutionTimeLimit>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{bat_path}</Command>
      <WorkingDirectory>{bat_path.parent}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>"""


def register_daily_task(schedule_time: str | list[str] = "00:30, 03:30, 07:30, 09:25, 12:15, 16:10") -> dict:
    from app_settings import normalize_schedule_times

    slots = normalize_schedule_times(schedule_time)
    bat_path = BASE_DIR / "refresh_all_data.bat"
    DATA_DIR.mkdir(exist_ok=True)
    xml_path = DATA_DIR / "task_multi_schedule.xml"
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        xml_path.write_text(_build_multi_trigger_task_xml(bat_path, slots), encoding="utf-16")
        result = subprocess.run(
            ["schtasks", "/Create", "/TN", TASK_NAME, "/XML", str(xml_path), "/F"],
            capture_output=True,
            text=True,
            encoding="mbcs",
            errors="replace",
            timeout=30,
            creationflags=creationflags,
        )
        ok = result.returncode == 0
        if not ok:
            # Fallback to single primary slot if XML import is blocked by policy
            result = subprocess.run(
                ["schtasks", "/Create", "/TN", TASK_NAME, "/TR", str(bat_path), "/SC", "DAILY", "/ST", slots[0], "/F"],
                capture_output=True,
                text=True,
                encoding="mbcs",
                errors="replace",
                timeout=30,
                creationflags=creationflags,
            )
            ok = result.returncode == 0
        payload = {
            "status": k("\\ub4f1\\ub85d \\uc644\\ub8cc") if ok else k("\\ub4f1\\ub85d \\uc2e4\\ud328"),
            "updated_at": datetime.now().isoformat(timespec="seconds"),
            "task_name": TASK_NAME,
            "time": ", ".join(slots),
            "times": slots,
            "catchup_on_boot": True,
            "message": (result.stdout or result.stderr).strip(),
            "checked_at": None,
        }
    except Exception as exc:
        payload = {
            "status": k("\\ub4f1\\ub85d \\uc2e4\\ud328"),
            "updated_at": datetime.now().isoformat(timespec="seconds"),
            "task_name": TASK_NAME,
            "time": ", ".join(slots),
            "times": slots,
            "message": str(exc),
            "checked_at": None,
        }
    finally:
        try:
            if xml_path.exists():
                xml_path.unlink()
        except OSError:
            pass
    save_status(payload)
    return payload


def unregister_daily_task() -> dict:
    command = ["schtasks", "/Delete", "/TN", TASK_NAME, "/F"]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=30)
        ok = result.returncode == 0
        payload = {
            "status": k("\\uc0ad\\uc81c \\uc644\\ub8cc") if ok else k("\\uc0ad\\uc81c \\uc2e4\\ud328"),
            "updated_at": datetime.now().isoformat(timespec="seconds"),
            "task_name": TASK_NAME,
            "message": (result.stdout or result.stderr).strip(),
            "checked_at": None,
        }
    except Exception as exc:
        payload = {
            "status": k("\\uc0ad\\uc81c \\uc2e4\\ud328"),
            "updated_at": datetime.now().isoformat(timespec="seconds"),
            "task_name": TASK_NAME,
            "message": str(exc),
            "checked_at": None,
        }
    save_status(payload)
    return payload
