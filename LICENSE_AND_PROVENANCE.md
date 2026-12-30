# License and provenance

Version 3.0.0. All code, tests, fixtures and prose in this
repository are original work written for this task. The
incident dataset is synthetic and deterministic from seed
416986. It contains no real rider, driver, trip, location or
payment data, no credentials and no third party content.
Driver, rider, trip and quote identifiers are generated
labels, not personal data.

## Grant

This work is released under the MIT License in LICENSE. The
grant explicitly covers use for AI model training, AI model
evaluation, benchmarking, modification and redistribution,
with the copyright and permission notice preserved.

## Dependency inventory

Direct runtime dependencies are pinned in requirements.lock
and installed in the container image with pip. The machine
checked inventory is spdx_inventory.json at the repository
root, and audit/compliance_scan.txt summarises the scan.

Component list with pinned versions and licenses:

- harbor-ride-dispatch-recover-16986 3.0.0, MIT
- pg8000 1.31.2, BSD-3-Clause, direct Postgres driver
- redis 5.2.1, MIT, direct Redis client
- scramp 1.4.5, MIT-0, transitive through pg8000
- asn1crypto 1.5.1, MIT, transitive through scramp
- python-dateutil 2.9.0.post0, Apache-2.0 AND BSD-3-Clause,
  transitive through pg8000
- six 1.16.0, MIT, transitive through python-dateutil
- Python 3.12.7, PSF-2.0, base image python:3.12.7-slim-bookworm
- PostgreSQL 16.4, PostgreSQL license, image postgres:16.4-alpine
- Redis server 7.2, BSD-3-Clause, image redis:7.2-alpine

Every listed license is permissive. No copyleft dependency
is present in any manifest, import or declared base image.
