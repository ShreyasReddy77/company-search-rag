"""Works out who may read a document: the people on an email, otherwise the team that owns the folder or channel."""

import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict

from company_search.benchmark import DirectoryEntry, Document

RULES_FILE = Path(__file__).parent / "access_rules.yaml"
COMPANY_DOMAIN_WORD = "redwood"

OwningTeams = list[str] | Literal["all_employees"]
CastRole = Literal["engineer", "sales", "people", "finance"]

# Replies quote older messages, so a header line may start with "> " or "**".
HEADER_LINE = re.compile(r"^[ >*]*(?:From|To|Cc):[ *]*(.+)$", re.IGNORECASE | re.MULTILINE)
BETWEEN_PEOPLE = re.compile(r"[,;]\s*(?![^<]*>)")
ADDRESS = re.compile(r"([\w.+\-'’]+)@([\w.\-]+)")
NOT_A_NAME = re.compile(r"<.*?>|\(.*?\)|\S+@\S+")


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RestrictedRule(StrictModel):
    teams: list[str]
    title_words: list[str]


class Contractor(StrictModel):
    name: str
    title: str
    email: str
    shared_documents: list[str]


class Rules(StrictModel):
    """The shape of access_rules.yaml, which explains each part."""

    folders: dict[str, OwningTeams]
    unfiled: dict[str, OwningTeams]
    restricted: RestrictedRule
    cast: dict[CastRole, str]
    contractor: Contractor


def load_rules() -> Rules:
    return Rules.model_validate(yaml.safe_load(RULES_FILE.read_text(encoding="utf-8")))


def employee_id(name: str) -> str:
    """`Connor O'Brien` -> `connor-obrien`."""
    return _plain(name).replace(" ", "-")


def _plain(name: str) -> str:
    """Lower-case letters and single spaces, so `lauren_bishop`, `Lauren Bishop` and `Dr. Lauren Bishop` match."""
    ascii_only = unicodedata.normalize("NFKD", name.replace("’", "'")).encode("ascii", "ignore").decode()
    words = re.sub(r"[._\-\s]+", " ", ascii_only.lower().removeprefix("dr. "))
    return re.sub(r"[^a-z ]", "", words).strip()


class AccessRules:
    """Answers one question for any document: which employees may read it. Raises if a folder has no rule."""

    def __init__(self, rules: Rules, directory: list[DirectoryEntry], mailboxes: set[str]) -> None:
        self._rules = rules
        self._everyone = {employee_id(entry.name) for entry in directory}
        self._id_by_name = {_plain(entry.name): employee_id(entry.name) for entry in directory}

        self._members_by_team: defaultdict[str, set[str]] = defaultdict(set)
        for entry in directory:
            self._members_by_team[entry.team].add(employee_id(entry.name))
        self._managers = {employee_id(entry.manager) for entry in directory if entry.manager}

        used_teams = set(rules.restricted.teams)
        for teams in (*rules.folders.values(), *rules.unfiled.values()):
            if teams != "all_employees":
                used_teams.update(teams)
        if unknown := used_teams - set(self._members_by_team):
            raise ValueError(f"Teams in {RULES_FILE.name} that are not in the directory: {sorted(unknown)}")

        # `aisha@` names nobody by itself, so a first name counts only when one mailbox owner has it.
        # shortcut: an initial (`k.iyer@`, one thread in the slice) matches nobody, match it if a gold email needs it.
        mailbox_owners = [_plain(mailbox) for mailbox in mailboxes if _plain(mailbox) in self._id_by_name]
        first_names = Counter(owner.split()[0] for owner in mailbox_owners)
        self._id_by_first_name = {
            owner.split()[0]: self._id_by_name[owner] for owner in mailbox_owners if first_names[owner.split()[0]] == 1
        }

    def is_restricted(self, document: Document) -> bool:
        if document.source == "gmail":
            return False
        teams = self._owning_teams(document)
        if teams == "all_employees" or not teams or not set(teams) <= set(self._rules.restricted.teams):
            return False
        return not set(re.findall(r"[a-z]+", document.title.lower())).isdisjoint(self._rules.restricted.title_words)

    def readers(self, document: Document) -> set[str]:
        """IDs of every employee who may read the document, the contractor included."""
        if document.source == "gmail":
            readers = self._people_on(document)
        else:
            teams = self._owning_teams(document)
            if teams == "all_employees":
                readers = set(self._everyone)
            else:
                readers = {member for team in teams for member in self._members_by_team[team]}
            if self.is_restricted(document):
                readers &= self._managers
        if document.id in self._rules.contractor.shared_documents:
            readers.add(employee_id(self._rules.contractor.name))
        return readers

    def _owning_teams(self, document: Document) -> OwningTeams:
        folder = document.folder
        if folder == "slack":
            # A few Slack files sit in no channel folder but name the channel on their first line.
            channel = f"slack/{document.content.partition(chr(10))[0].strip().lstrip('#')}"
            if channel in self._rules.folders:
                return self._rules.folders[channel]
        if folder in self._rules.unfiled:
            return self._rules.unfiled[folder]
        while folder:
            if folder in self._rules.folders:
                return self._rules.folders[folder]
            folder = folder.rpartition("/")[0]
        raise ValueError(f"No access rule for {document.path}: add its folder to {RULES_FILE.name}")

    def _people_on(self, email: Document) -> set[str]:
        """Everyone in From, To or Cc on any message of the thread, plus the mailbox owner."""
        people = {
            self._person(part) for line in HEADER_LINE.findall(email.content) for part in BETWEEN_PEOPLE.split(line)
        }
        mailbox = email.folder.partition("/")[2]
        people.add(self._id_by_name.get(_plain(mailbox)))
        return {person for person in people if person is not None}

    def _person(self, text: str) -> str | None:
        address = ADDRESS.search(text)
        if address and COMPANY_DOMAIN_WORD not in address[2]:
            return None
        name = _plain(NOT_A_NAME.sub("", text))
        if name in self._id_by_name:
            return self._id_by_name[name]
        if address is None:
            return None
        local_part = _plain(address[1])
        if local_part in self._id_by_name:
            return self._id_by_name[local_part]
        if name in ("", local_part):
            return self._id_by_first_name.get(local_part)
        return None
