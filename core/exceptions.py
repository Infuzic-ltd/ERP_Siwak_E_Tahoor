class BusinessRuleError(Exception):
    """Raised by service functions when an operation violates a business rule.

    Views catch this and show the message to the user instead of a 500 page.
    """
