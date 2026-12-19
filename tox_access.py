"""Temporary offline whitelist entries, scoped to one server directory."""

import json
from pathlib import Path

import files
import modsync


def _profiles(path):
    result = json.loads(path.read_bytes())
    if not isinstance(result, list) or any(
        not isinstance(p.get("name"), str) for p in result
    ):
        raise ValueError("Проверьте файл " + path.name)
    return result


class GuestList:
    def __init__(self, server):
        self.home = Path(server)
        self.path = self.home / "whitelist.json"
        self.changes = self.home / ".fkae-guests.json"

    def add(self, nick):
        profile = files.offline_profile(nick)
        entries = _profiles(self.path)
        ops = self.home / "ops.json"
        if ops.exists() and any(
            p["name"].casefold() == nick.casefold() for p in _profiles(ops)
        ):
            raise ValueError("Ник оператора нельзя выдать гостю.")
        for item in entries:
            if item["name"].casefold() == nick.casefold():
                if item["name"] != nick or item["uuid"] != profile["uuid"]:
                    raise ValueError(
                        "Имя уже занято. Проверьте регистр и белый список."
                    )
                return False
        previous = _profiles(self.changes) if self.changes.exists() else []
        if profile not in previous:
            modsync.atomic(self.changes, [*previous, profile])
        modsync.atomic(self.path, [*entries, profile])
        return True

    def clear(self, only=None):
        if not self.changes.exists():
            return
        previous = _profiles(self.changes)
        remove = [p for p in previous if not only or p["name"] == only]
        entries = _profiles(self.path)
        updated = [p for p in entries if p not in remove]
        if updated != entries:
            modsync.atomic(self.path, updated)
        remaining = [p for p in previous if p not in remove]
        if remaining:
            modsync.atomic(self.changes, remaining)
        else:
            self.changes.unlink()
