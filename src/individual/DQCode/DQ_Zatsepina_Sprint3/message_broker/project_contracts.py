"""Strict shared-contract profile; legacy demonstrations remain unchanged."""
import json
from pathlib import Path
from jsonschema import Draft202012Validator, FormatChecker
from .core import ValidationStrategy, MessageValidationError

class SchemaValidation(ValidationStrategy):
    def __init__(self, queue):
        schema = json.loads((Path(__file__).parent / "schemas" / (queue + ".v1.json")).read_text(encoding="utf-8"))
        self.validator = Draft202012Validator(schema, format_checker=FormatChecker())
    def validate(self, message):
        error = next(self.validator.iter_errors(dict(message.body)), None)
        if error:
            raise MessageValidationError(f"Schema check failed: {error.validator}")

def configure_project_contracts(broker):
    for queue in (broker.labeling_queue, broker.cases_queue):
        queue.set_validation_strategy(SchemaValidation(queue.name))
    return broker
