from dataclasses import dataclass


@dataclass(frozen=True)
class Column:
    """Declarative column for the generic list template.

    fmt: "" | "money" (uses row.currency) | "pkr" | "qty" | "date" | "datetime" | "badge" | "bool"
    """

    label: str
    accessor: str
    fmt: str = ""
    link: bool = False
    align: str = ""
