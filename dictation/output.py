"""Insert finalized recognition events into the focused input."""
import json

from injector import get_injector


class TextOutput:
    mode = "final"

    def __init__(self, config, supports_live):
        self.config = config
        self.injector = None
        if not config.args.stdout:
            self.injector = get_injector(config.typing_backend, config.typing_delay_ms, config.typing_method)

    def consume(self, events):
        for event in events:
            if event["type"] != "commit":
                continue
            if self.config.args.stdout:
                print(json.dumps(event, ensure_ascii=False), flush=True)
            else:
                self.injector.type_text(event["text"])

    def close(self):
        pass
