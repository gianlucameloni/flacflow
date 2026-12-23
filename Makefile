.PHONY: release-macos-check release-macos-dry-run release-macos

release-macos-check:
	python3 packaging/release_macos.py check

release-macos-dry-run:
	python3 packaging/release_macos.py dry-run

release-macos:
	python3 packaging/release_macos.py publish
