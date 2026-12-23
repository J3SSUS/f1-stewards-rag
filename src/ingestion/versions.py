"""Which article versions an issue opens, extends and closes (spec 03, step 11).

A version covers a range of consecutive issues of one code and section, given here as positions
in the order of `effective_from`. `compare` puts the articles of one issue at its position and
works out the versions again, so issues can be loaded in any order, an issue can arrive between
two others, and loading one again after a parser fix moves only what changed.

- Only the text makes a version. A new title or parent does not: they are those of the first issue
  of the version.
- A version keeps its `article_id` while its text is the same.
- An article that disappears and comes back has two versions, even with the same text.
"""

import hashlib
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace

from src.ingestion.parsers.regulation import Article


@dataclass(frozen=True)
class Version:
    ref: str
    parent_ref: str | None
    title: str | None
    text: str
    first: int  # position of the first issue with this text
    last: int  # and of the last one, included
    article_id: int | None = None  # empty until it is stored

    @property
    def sha256(self) -> str:
        return text_sha256(self.text)


@dataclass(frozen=True)
class Changes:
    delete: list[Version] = field(default_factory=list)
    update: list[Version] = field(default_factory=list)
    insert: list[Version] = field(default_factory=list)
    # against the previous issue, for the report
    new: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)


def text_sha256(text: str) -> str:
    """Whitespace does not count: a new line break, or the space that a struck-out word leaves, is
    not a new version."""
    return hashlib.sha256("".join(text.split()).encode()).hexdigest()


def compare(stored: list[Version], position: int, articles: list[Article]) -> Changes:
    """What to write so that the issue at `position` has exactly `articles`."""
    repeated = [ref for ref, count in Counter(a.ref for a in articles).items() if count > 1]
    if repeated:
        raise ValueError(f"An article appears twice: {repeated[0]}")
    now = {a.ref: a for a in articles}
    before: dict[str, list[Version]] = defaultdict(list)
    for version in stored:
        before[version.ref].append(version)
    changes = Changes()
    for ref in [*now, *(ref for ref in before if ref not in now)]:
        _article(changes, before[ref], position, now.get(ref))
    return changes


def _article(
    changes: Changes, stored: list[Version], position: int, article: Article | None
) -> None:
    timeline = {i: v for v in stored for i in range(v.first, v.last + 1)}
    previous = timeline.get(position - 1)
    timeline.pop(position, None)
    if article:
        ref, parent, title, text = article.ref, article.parent_ref, article.title, article.text
        timeline[position] = Version(ref, parent, title, text, position, position)
        if previous is None:
            changes.new.append(ref)
        elif previous.sha256 != timeline[position].sha256:
            changes.changed.append(ref)
    elif previous:
        changes.removed.append(previous.ref)

    versions: list[Version] = []
    for i, content in sorted(timeline.items()):
        if versions and versions[-1].last == i - 1 and versions[-1].sha256 == content.sha256:
            versions[-1] = replace(versions[-1], last=i)
        else:
            versions.append(replace(content, first=i, last=i, article_id=None))

    left = {v.article_id: v for v in stored}
    for version in versions:
        same = next(
            (
                old
                for old in left.values()
                if old.sha256 == version.sha256
                and old.first <= version.last
                and version.first <= old.last
            ),
            None,
        )
        if same is None:
            changes.insert.append(version)
            continue
        del left[same.article_id]
        version = replace(version, article_id=same.article_id)
        if version != same:
            changes.update.append(version)
    changes.delete.extend(left.values())
