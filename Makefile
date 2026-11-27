.PHONY: test lint run
test:
	python3 -W error::ResourceWarning -m unittest discover -s tests -t . -v

lint:
	python3 -m compileall -q brv tests
	bash -n examples/restore-postgres.sh examples/restore-mysql.sh

run:
	python3 -m brv run -c examples/config.example.json
