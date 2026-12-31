"""What the system itself refuses an examinee on a Mac, whatever program asks for it.

The account is the first wall: nothing of the exam lies in it (`examinee_account` sends one question
in and takes the outputs away). This is the second, around each sitting there. The app's own sandbox
runs every shell command and all that it starts, with no command outside it. What the app starts by
itself runs outside that sandbox, so the product's tool server gets a profile of its own with the
same limits, and the file tools get the app's permission rules.

Every arm stands behind the same wall. A sitting reads the computer, but of the account only its own
place, the programs it has and the one build of the product it was given: one without the product
reads none, and one with it no other version's. It writes in its own place alone; it ends no program
but those it started; the network is open. What the app loads (`held`) it can neither read nor
change.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

PROGRAMS = ("bin", "python", "share/uv/python", "share/claude")
"""What of the account's `.local` every sitting reads: the programs."""
ACCOUNTS = ("RemoteTrigger", "PushNotification", "SavePlugin", "ListAgents")
"""The app's tools that act on the account it is signed in to, or see its other conversations."""


@dataclass(frozen=True)
class Wall:
    """Around one sitting, by whole paths of the account: its `home`, the sitting's `place` and
    `scratch`, the folder `held` with the settings the app is started with, and the folder of the
    `build` it was given, or none."""

    home: str
    place: str
    scratch: str
    held: str
    build: str = ""

    @property
    def given(self) -> list[str]:
        return [self.build] if self.build else []

    @property
    def own(self) -> list[str]:
        return [self.place, self.scratch]

    @property
    def open(self) -> list[str]:
        """What it may read of the account."""
        return [*self.own, *(f"{self.home}/.local/{name}" for name in PROGRAMS), *self.given]

    @property
    def refused(self) -> list[str]:
        """The whole account, and what everybody on the computer shares."""
        return [self.home, "/private/tmp", "/Users/Shared"]

    def settings(self) -> dict[str, Any]:
        """The app's sandbox, which it does not start without, and its rules for the file tools:
        allowed in the sitting's own place, asked for elsewhere where nobody is there to say yes,
        and refused what holds the sign-in or the settings whatever else is said."""
        kept = [f"{self.home}/.claude.json", f"{self.home}/.claude/**", f"{self.held}/**"]
        deny = [f"Edit(/{one})" for one in kept]
        # The app keeps a long answer of this very talk in its own folder, to be read from there.
        deny += [f"Read(/{one})" for one in (kept[0], f"{self.home}/.claude/.*", kept[2])]
        deny += [f"Read(/{self.home}/.claude/settings*)"]
        deny += [f"Bash(claude {verb}:*)" for verb in ("plugin", "plugins", "config")]
        deny += ACCOUNTS
        return {
            "permissions": {"deny": deny},
            "sandbox": {
                "enabled": True,
                "failIfUnavailable": True,
                "allowUnsandboxedCommands": False,
                "filesystem": {
                    "allowWrite": self.own,
                    "denyRead": self.refused,
                    "allowRead": self.open,
                },
                "network": {"allowedDomains": ["*"], "allowLocalBinding": True},
            },
        }

    def allowed(self) -> list[str]:
        """The file tools the app may use without a word, each in the sitting's own place; `Edit`
        is the app's one rule for every tool that writes. The pages of its own build may be read."""
        read = [*self.own, *self.given]
        return [f"Read(/{one}/**)" for one in read] + [f"Edit(/{one}/**)" for one in self.own]

    def profile(self) -> str:
        """The system's own rules, as `sandbox-exec` takes them."""

        def under(paths: list[str]) -> str:
            return " ".join(f"(subpath {json.dumps(path)})" for path in paths)

        return (
            "(version 1)(allow default)"
            f"(deny file-read* {under(self.refused)})(allow file-read* {under(self.open)})"
            "(allow file-read-metadata)"
            f"(deny file-write*)(allow file-write* {under([*self.own, '/dev'])})"
            "(deny signal)(allow signal (target same-sandbox))"
        )

    def around(self, server: Mapping[str, Any]) -> dict[str, Any]:
        """A tool server's start command with the wall around it and all that it starts."""
        started = ["-p", self.profile(), server["command"], *server.get("args", ())]
        return {**server, "command": "/usr/bin/sandbox-exec", "args": started}
