from __future__ import annotations

from dataclasses import dataclass
from typing import Callable


@dataclass
class Command:
    apply: Callable[[], None]
    revert: Callable[[], None]


class CommandStack:
    def __init__(self): self.undo_stack: list[Command] = []; self.redo_stack: list[Command] = []
    def execute(self, command: Command): command.apply(); self.undo_stack.append(command); self.redo_stack.clear()
    def undo(self):
        if self.undo_stack:
            command = self.undo_stack.pop(); command.revert(); self.redo_stack.append(command)
    def redo(self):
        if self.redo_stack:
            command = self.redo_stack.pop(); command.apply(); self.undo_stack.append(command)
