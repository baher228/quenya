# Quenya AWS rehearsal

## Direct London restore

A PostgreSQL 17 restore into a disposable database on rehearsal RDS reproduced all 26 table manifests and sequence states. The catalogue and embedding counts matched the source snapshot and all 47 indexes were valid.

| Measurement | VPS through Session Manager | Direct London |
| --- | ---: | ---: |
| pg_restore | 4,383 s | 93 s |
| Restore including reconciliation | 4,441.1 s | 126.2 s |
| Runner including decryption and database cleanup | 4,446 s | 132 s |

The source re-encrypted the archive for a one-use recipient generated on the London runner. Preparing and uploading the encrypted copy took 18 seconds. The original snapshot checksum passed after the drill. The temporary database, login, transfer objects and CloudFormation stack were removed.

## Application and recovery checks

- One Fargate task served two synthetic users over task-local HTTP. All 18,375 requests returned expected responses at 10 requests/s for 30 minutes and 25 requests/s for 15 seconds. Route p95 ranged from 13 to 19 ms. During the test 363 batches inserted 25 synthetic rows each.
- A replacement worker completed an interrupted job once. The stale completion and another owner's read were rejected. Waitlist approval, duplicate rejection, invitation redemption, tester restrictions, logout and rate limiting passed.
- RDS failover and a separate snapshot restore passed. The restored database matched the original export. Independent scraper files matched the backup manifest.

## Before switching

The direct restore met the one-hour logical recovery target. The measurement excludes provisioning, source freeze and export, media synchronization and routing. Test the full maintenance interval, including signed-in device journeys and the production importer. The source continued to change during rehearsal. Use a fresh consistent export and reconcile every table, sequence, media object and scraper file before enabling writes. Follow the [release gates](../../docs/aws-migration.md#rollout-and-release-gates).
