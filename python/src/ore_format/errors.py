"""Errors raised by the ORE Python port."""


class OreInputError(ValueError):
    """The deal is not usable as given (for example a required field is missing).

    `path` is a JSON Pointer-style location such as `rentRoll.leases[0].leaseId`
    (empty when the problem is the file as a whole).
    """

    def __init__(self, message, path=""):
        super().__init__(message if not path else f"{path}: {message}")
        self.path = path
