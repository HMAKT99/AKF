"""AKF callback handler for LangChain."""

from __future__ import annotations

from typing import Any, Optional
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler

import akf
from akf.provenance import compute_integrity_hash


class AKFCallbackHandler(BaseCallbackHandler):
    """LangChain callback that wraps chain outputs in AKF metadata.

    One AKF unit per top-level chain run (nested sub-runnables are not
    recorded twice). String, message and dict outputs are all captured.

    Usage:
        handler = AKFCallbackHandler(agent_id="my-agent", classification="internal")
        chain.invoke(input, config={"callbacks": [handler]})
        # Access AKF units via handler.units
    """

    def __init__(
        self,
        agent_id: str = "langchain-agent",
        classification: str = "internal",
        default_confidence: float = 0.7,
    ):
        self.agent_id = agent_id
        self.classification = classification
        self.default_confidence = default_confidence
        self.units: list[akf.AKF] = []

    def _record(self, text: str, source: str) -> None:
        unit = akf.create(
            text,
            confidence=self.default_confidence,
            source=source,
            ai_generated=True,
        )
        unit = unit.model_copy(update={"agent": self.agent_id,
                                       "classification": self.classification})
        unit = unit.model_copy(update={"integrity_hash": compute_integrity_hash(unit)})
        self.units.append(unit)

    def on_chain_end(
        self,
        outputs: Any,
        *,
        run_id: Optional[UUID] = None,
        parent_run_id: Optional[UUID] = None,
        **kwargs: Any,
    ) -> None:
        """Wrap the output of a top-level chain run in AKF metadata."""
        if parent_run_id is not None:
            return  # a step inside a larger chain; the outer run records the result
        if isinstance(outputs, str):
            if outputs.strip():
                self._record(outputs, "langchain:output")
        elif isinstance(outputs, dict):
            for key, value in outputs.items():
                text = getattr(value, "content", value)
                if isinstance(text, str) and text.strip():
                    self._record(text, f"langchain:{key}")
        else:
            text = getattr(outputs, "content", None)  # AIMessage and friends
            if isinstance(text, str) and text.strip():
                self._record(text, "langchain:output")
