from abc import ABC, abstractmethod
from dataclasses import dataclass
import os


@dataclass(frozen=True)
class FetchConfig:
    user_agent: str
    accept: str
    accept_language: str
    max_time: int
    max_redirs: int
    retry: int
    max_filesize: int
    host_user_agents: tuple[tuple[str, str], ...] = ()
    host_timeouts: tuple[tuple[str, float], ...] = ()

    def user_agent_for(self, host: str) -> str:
        host = host.lower().rstrip(".")
        for suffix, agent in self.host_user_agents:
            if host == suffix or host.endswith("." + suffix):
                return agent
        return self.user_agent

    def timeout_for(self, host: str) -> float | None:
        """Per-host timeout override in seconds (subdomains match), or None."""
        host = host.lower().rstrip(".")
        for suffix, seconds in self.host_timeouts:
            if host == suffix or host.endswith("." + suffix):
                return seconds
        return None


# Reddit answers 403 to browser-like agents from this host but serves feeds to a
# descriptive client agent, as its API rules ask for.
_DEFAULT_HOST_USER_AGENTS = "reddit.com=homelab-web-search/1.0 (personal feed reader)"


def _parse_host_user_agents(raw: str) -> tuple[tuple[str, str], ...]:
    pairs = []
    for entry in raw.split("|"):
        host, sep, agent = entry.partition("=")
        if sep and host.strip() and agent.strip():
            pairs.append((host.strip().lower(), agent.strip()))
    return tuple(pairs)


def _parse_host_timeouts(raw: str) -> tuple[tuple[str, float], ...]:
    pairs = []
    for entry in raw.split("|"):
        host, sep, value = entry.partition("=")
        if not (sep and host.strip() and value.strip()):
            continue
        try:
            seconds = float(value.strip())
        except ValueError:
            continue
        if seconds > 0:
            pairs.append((host.strip().lower(), seconds))
    return tuple(pairs)


class FetchHeaders(ABC):
    @abstractmethod
    def headers(self) -> FetchConfig:
        raise NotImplementedError


# The recommended browser-like header set for the httpx fetch client (the
# selector name is kept for compatibility with existing .env files).
class CurlRecommendedHeaders(FetchHeaders):
    def headers(self) -> FetchConfig:
        return FetchConfig(
            user_agent=os.environ.get("FETCH_USER_AGENT")
            or (
                "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
            ),
            accept=os.environ.get("FETCH_ACCEPT")
            or "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            accept_language=os.environ.get("FETCH_ACCEPT_LANGUAGE") or "en-US,en;q=0.9",
            max_time=int(os.environ.get("FETCH_MAX_TIME") or "30"),
            max_redirs=int(os.environ.get("FETCH_MAX_REDIRS") or "5"),
            retry=int(os.environ.get("FETCH_RETRY") or "2"),
            max_filesize=int(os.environ.get("FETCH_MAX_FILESIZE") or "50000000"),
            host_user_agents=_parse_host_user_agents(
                os.environ.get("FETCH_HOST_USER_AGENTS") or _DEFAULT_HOST_USER_AGENTS
            ),
            host_timeouts=_parse_host_timeouts(os.environ.get("FETCH_HOST_TIMEOUTS") or ""),
        )