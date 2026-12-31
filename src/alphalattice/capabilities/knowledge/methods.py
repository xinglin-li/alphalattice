"""What each figure of ours rests on: the records of `alphalattice.methods`, and how one is told.

A record is of a result by one recipe, never of a function. Its numbers are the code's own: each is
named by the constant it is, and read from there as the record is told, so that no record can say a
window the code no longer uses.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from functools import cache
from importlib import import_module, resources
from string import Formatter
from types import MappingProxyType
from typing import Annotated, Any, Final

from pydantic import Field, StringConstraints

import alphalattice.methods as records
from alphalattice.capabilities.domain_contracts.domain.base import DomainModel

from .known import Language, Names, Words, known_sources

type MethodId = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9]*(-[a-z0-9]+)+$")]
"""A record's name, of two words or more: one alone could stand in any sentence."""
type InCode = Annotated[str, StringConstraints(pattern=r"^alphalattice[\w.]*:[A-Za-z_][\w.]*$")]
"""A name in the code, `module:name`; `module:name.field` is a field of it, or a place in it."""

SAID: Final = ("name", "question", "gives", "how", "why", "aside", "assumes", "needs")
"""The parts of a record that are told as they stand, in the order a reader meets them."""

LIBRARY_PAGES: Final = MappingProxyType(
    {
        "numpy": "https://numpy.org/doc/stable/reference/generated/{}.html",
        "scipy": "https://docs.scipy.org/doc/scipy/reference/generated/{}.html",
        "sklearn": "https://scikit-learn.org/stable/modules/generated/{}.html",
        "statsmodels": "https://www.statsmodels.org/stable/generated/{}.html",
    }
)
"""Where each library documents an object of its own, by the object's dotted name."""


class Told(DomainModel):
    """Words in both languages."""

    en: Words
    zh: Words


class Failing(DomainModel):
    """When a method fails, how a reader sees it, and what to use then."""

    when: Told
    seen: Told
    then: Told


class Check(DomainModel):
    """What a method was held against, and the test that does it again; none where no test does."""

    against: Told
    test: Annotated[str, StringConstraints(pattern=r"^tests/[\w/]+\.py::\w+$")] | None


class Example(DomainModel):
    """One case worked through with its numbers, which a reader can run again as it stands. It
    needs the libraries alone, and nothing of ours."""

    given: Told
    run: tuple[str, ...] = Field(min_length=1)
    """Its lines of Python."""
    numbers: tuple[str, ...] = ()
    """The record's numbers those lines hold, each in a variable of its name. Every other number in
    them is the case's own, as `given` tells it."""
    prints: tuple[str, ...] = Field(min_length=1)
    """What they print, line by line."""
    means: Told


class Formula(DomainModel):
    """One calculation of a method, as its documents set it."""

    gives: Told
    """What it works out, in a few words."""
    tex: Words
    """In TeX. A number stands in it as a letter, which `where` gives from the code."""
    where: Told
    """What each letter is. `(3)` in it is the record's third formula, as a page numbers them."""
    states: bool = False
    """It states what a test asks, and works out no number."""
    source: str | None = None
    """The paper this formula follows, by its key; `where` says in what ours differs."""


class Guide(DomainModel):
    """The section of a library's own user guide that explains the method, at one revision of its
    source, so that what is read there cannot change under the record."""

    distribution: str = Field(pattern=r"^[a-z][a-z0-9-]*$")
    """The library's name on the package index."""
    revision: str = Field(pattern=r"^[0-9a-f]{40}$")
    """The commit of its source, of the version the product ships with."""
    path: str = Field(pattern=r"^(\w[\w.-]*/)*\w[\w.-]*\.(rst|md)$")
    """The guide's file, from the root of that source."""
    section: str = Field(min_length=1)
    """The section's heading as it stands there."""
    address: str = Field(pattern=r"^https://")
    """Where a reader finds the section."""


class Verdict(DomainModel):
    """One answer a test can give, and when it gives it."""

    says: Told
    """The word a reader meets in the Workbench or in an answer."""
    when: Told


class Hypothesis(DomainModel):
    """What a test asks, told before any formula."""

    null: Told
    """What holds unless the test speaks against it."""
    statistic: Told
    error: Told
    """How the statistic's error is estimated."""
    verdicts: tuple[Verdict, ...] = Field(min_length=1)


class Method(DomainModel):
    """One result by one recipe. A change of its goal, its clock or what may be said of it is
    another method; a change of a number alone is the next `version` of the same."""

    id: MethodId
    """What a tool's declaration, another record and a question name it by, and its file's name. It
    stays with the recipe, whatever its words become."""
    version: int = Field(ge=1)
    name: Told
    question: Told
    """What a reader wants to know who needs it, as they would ask it."""
    asks: Names
    """What a person may type for it: the trade's words, its short forms, and words near to it."""
    gives: Told
    how: Told
    tests: Hypothesis | None = None
    """Absent where the method tests nothing."""
    formulas: tuple[Formula, ...] = ()
    """Its calculations, where a formula says them best."""
    numbers: dict[
        Annotated[str, StringConstraints(pattern=r"^[a-z_]+$")], InCode | tuple[InCode, ...]
    ]
    """Each number the words name in braces, by its constant; of several, their sum."""
    sources: tuple[str, ...] = ()
    """The papers it comes from, by their keys."""
    ours: Told | None = None
    """What of it is our own, and why."""
    library: tuple[Annotated[str, StringConstraints(pattern=r"^[a-z]\w*(\.\w+)+$")], ...] = ()
    """The library's objects that do the work, or that it was held against."""
    why: Told
    aside: Told
    """What was set aside."""
    assumes: Told
    fails: Failing
    guide: Guide | None = None
    """Absent where no library explains it well enough."""
    needs: Told
    """The least it needs."""
    example: Example | None = None
    parts: tuple[MethodId, ...] = ()
    checked: tuple[Check, ...] = Field(min_length=1)
    code: tuple[InCode, ...] = Field(min_length=1)


@cache
def methods() -> Mapping[str, Method]:
    """Every record by the id it holds, read from the package once a process."""
    files = sorted(resources.files(records).iterdir(), key=lambda file: file.name)
    held = [
        Method.model_validate_json(file.read_bytes())
        for file in files
        if file.name.endswith(".json")
    ]
    return MappingProxyType({one.id: one for one in held})


def in_code(name: str) -> Any:
    """What a name in the code stands for: an object, a field of it, a place in it, or the default
    of a model's field."""
    module, _, path = name.partition(":")
    found: Any = import_module(module)
    for part in path.split("."):
        fields = getattr(found, "model_fields", {})
        if part.isdigit():
            found = found[int(part)]
        elif part in fields and isinstance(found, type):
            found = fields[part].default
        else:
            found = getattr(found, part)
    return found


def numbers_of(key: str, fields: Collection[str] | None = None) -> Mapping[str, float]:
    """A record's numbers as the code has them now."""
    named = methods()[key].numbers
    return MappingProxyType(
        {
            name: sum(in_code(one) for one in ((at,) if isinstance(at, str) else at))
            for name, at in named.items()
            if fields is None or name in fields
        }
    )


def method_words(key: str, language: Language, parts: Collection[str]) -> dict[str, Any]:
    """Tell selected parts, reading only the numeric defaults they mention."""
    method = methods()[key]
    words: dict[str, str] = {
        part: getattr(getattr(method, part), language) for part in parts if part != "fails"
    }
    failure = (
        {part: getattr(getattr(method.fails, part), language) for part in ("when", "seen", "then")}
        if "fails" in parts
        else {}
    )
    read = Formatter().parse
    fields = {
        field
        for line in (*words.values(), *failure.values())
        for _, field, _, _ in read(line)
        if field is not None
    }
    numbers = numbers_of(key, fields)
    return {
        **{part: line.format(**numbers) for part, line in words.items()},
        **(
            {"fails": {part: line.format(**numbers) for part, line in failure.items()}}
            if failure
            else {}
        ),
    }


def method_told(key: str, language: Language = "en") -> dict[str, Any]:
    """One record as a page or an answer gives it, in one language, its numbers filled in and its
    papers written out. No place in the code is told: a reader of it asks the files."""
    one, numbers = methods()[key], numbers_of(key)

    def said(part: Told) -> str:
        words: str = getattr(part, language)
        return words.format(**numbers)

    papers = [known_sources()[source] for source in one.sources]
    return {
        "id": key,
        "version": one.version,
        **{part: said(getattr(one, part)) for part in SAID},
        **(
            {
                "tests": {
                    **{
                        part: said(getattr(one.tests, part))
                        for part in ("null", "statistic", "error")
                    },
                    "verdicts": [
                        {"says": said(verdict.says), "when": said(verdict.when)}
                        for verdict in one.tests.verdicts
                    ],
                }
            }
            if one.tests
            else {}
        ),
        "formulas": [
            {
                "gives": said(formula.gives),
                "tex": formula.tex,
                "where": said(formula.where),
                **({"source": formula.source} if formula.source else {}),
            }
            for formula in one.formulas
        ],
        "sources": [
            {"title": paper.title, "cited": paper.cited, "address": paper.address}
            for paper in papers
        ],
        **({"ours": said(one.ours)} if one.ours else {}),
        "library": [{"name": name, "address": library_page(name)} for name in one.library],
        "fails": {part: said(getattr(one.fails, part)) for part in ("when", "seen", "then")},
        **(
            {"guide": {"name": one.guide.section, "address": one.guide.address}}
            if one.guide
            else {}
        ),
        **(
            {
                "example": {
                    "given": said(one.example.given),
                    "run": list(one.example.run),
                    "prints": list(one.example.prints),
                    "means": said(one.example.means),
                }
            }
            if one.example
            else {}
        ),
        "parts": [{"id": at, "name": said_name(at, language)} for at in one.parts],
        "checked": [
            {"against": said(check.against), "again": check.test is not None}
            for check in one.checked
        ],
    }


def library_page(name: str) -> str:
    """Where a library's object is documented by its own makers."""
    return LIBRARY_PAGES[name.partition(".")[0]].format(name)


def library_distribution(name: str) -> str:
    """The installed distribution that supplies a declared library API."""
    package = name.partition(".")[0]
    return "scikit-learn" if package == "sklearn" else package


def library_object(name: str) -> Any:
    """Resolve an installed library's object, including a member declared on a class."""
    module, _, member = name.rpartition(".")
    try:
        owner = import_module(module)
    except ModuleNotFoundError as error:
        if not module or error.name != module:
            raise
        owner = library_object(module)
    return getattr(owner, member)


def missing_library_objects(record: Method) -> tuple[str, ...]:
    """Name declared APIs whose installed object or documentation address is missing."""
    missing = []
    for name in record.library:
        try:
            library_page(name)
            library_object(name)
        except (ImportError, AttributeError, KeyError):
            missing.append(name)
    return tuple(missing)


def said_name(key: str, language: Language) -> str:
    """A method's name in one language."""
    name: str = getattr(methods()[key].name, language)
    return name


__all__ = [
    "LIBRARY_PAGES",
    "SAID",
    "Check",
    "Example",
    "Failing",
    "Formula",
    "Guide",
    "Hypothesis",
    "Method",
    "MethodId",
    "Told",
    "Verdict",
    "in_code",
    "library_distribution",
    "library_object",
    "library_page",
    "method_told",
    "method_words",
    "methods",
    "missing_library_objects",
    "numbers_of",
    "said_name",
]
