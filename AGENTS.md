# AGENTS.md

## Project

Fewspy provides an intuitive, Python-native interface to the Delft-FEWS PI REST Web Service.

The [FEWS API](https://publicwiki.deltares.nl/display/FEWSDOC/FEWS+PI+REST+Web+Service) is the source of truth for terminology, operations and semantics.

## Design principles

- Follow FEWS terminology and Python naming conventions: `GET /filters` → `get_filters()`, `locationId` → `location_id`.
- Prioritize intuitive, discoverable and fully typed public interfaces.
- Keep interfaces simple and encapsulate implementation complexity.
- Preserve FEWS semantics, metadata and time-series identity.
- Parallel retrieval must preserve request and response semantics.
- Keep application-specific logic outside Fewspy.
- Preserve backwards compatibility unless explicitly agreed otherwise.

## Development

- Support all maintained stable Python versions where dependencies permit. Drop versions at end of life and add new releases once compatibility is verified.
- Keep Python version constraints, package classifiers, CI test matrices and lint targets aligned.
- Test public API behaviour independently of live FEWS services.
- Update documentation and tests when public behaviour changes.
- Run `pixi run lint` and relevant tests before submitting changes.
