from __future__ import annotations
from abc import ABC, abstractmethod


class InstrumentationBase(ABC):
    name: str

    def __init__(
        self,
        *,
        correlation_header: str = "X-Correlation-ID",
        overwrite_existing_header: bool = False,
    ):
        self.correlation_header = correlation_header
        self.overwrite_existing_header = overwrite_existing_header
        self._is_installed = False

    def install(self) -> None:
        if self._is_installed:
            return

        self._install()
        self._is_installed = True

    def uninstall(self) -> None:
        if not self._is_installed:
            return

        self._uninstall()
        self._is_installed = False

    @property
    def is_installed(self) -> bool:
        return self._is_installed

    @abstractmethod
    def _install(self) -> None:
        raise NotImplementedError("install method must be implemented by subclasses")

    @abstractmethod
    def _uninstall(self) -> None:
        raise NotImplementedError("uninstall method must be implemented by subclasses")
