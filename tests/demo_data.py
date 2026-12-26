"""Run actual hooks in temporary projects, without an agent or network."""
import json
import tempfile
from pathlib import Path
from demo import Project


def main():
    with tempfile.TemporaryDirectory() as tmp:
        file = "out/comments.jsonl"
        p = Project(Path(tmp), {"required_text": {file: ["review.text"]}})
        for record, expected in [
            ({"review": {}}, "missing"),
            ({"review": {"text": "Good coffee"}}, "PASS"),
            ({"review": {"text": "Good"}}, "shortened"),
        ]:
            result = p.call(path=file, value=json.dumps(record))
            print(result)
            assert expected in result
        assert "Good coffee" not in next(p.data.glob("*.jsonl")).read_text()


if __name__ == "__main__":
    main()
