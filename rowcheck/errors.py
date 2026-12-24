"""Exceptions that the command line turns into one plain-English line."""


class RowcheckError(Exception):
    """Base class. Anything derived from this is an expected failure."""


class InputError(RowcheckError):
    """A data file is missing, unreadable or not what it claims to be."""


class ConfigError(RowcheckError):
    """The rule file or a command line value is wrong."""
