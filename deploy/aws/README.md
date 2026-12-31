# Production sites

The London QuenyaSites stack serves app.quenya.co.uk and quenya.co.uk through CloudFront. www redirects to the apex. Keep the ACM validation records in DNS. The viewer function limits marketing API routes and sets the viewer IP. CloudFront injects the production origin token and disables caching for dynamic paths. Rotate the resolved origin header alongside the API token.

- For infrastructure changes, run `npm ci --ignore-scripts` and `npm test` here, then `node web.js <us-east-1-certificate-arn> <production-operator-role-arn>` and save stdout as UTF-8 JSON outside Git. Review the QuenyaSites change set in eu-west-2. Keep all three DNS aliases pointed at the Domain output, with apex flattening.
- To enable automatic publishing after CI passes on main, deploy publisher.json as QuenyaSitePublisher in London and set the GitHub repository variable QUENYA_SITES_ROLE_ARN to its RoleArn output. Verify the immutable repository subject with the GitHub OIDC customization API first. If GitHub OIDC already exists, reference the existing provider instead of creating another. Clear the variable to pause publishing.
- For manual publishing, run `npm ci` and `npm run build` separately in frontend and marketing. With production operator credentials and boto3, run `python deploy/aws/publish_sites.py` from the repository root. It verifies versioned objects and checksums before switching HTML. To roll back, rebuild and publish the previous revision. Keep old hashed assets available.
- Check the app root, /admin, /open, /api/ready and /api/health. Check the release digest and catalogue count. Verify unauthenticated /api/items and /internal/vinted/search reject requests. Check the marketing root, /privacy, /api/featured-outfits and www redirect.
- Release ECS images separately through QuenyaProduction ImageDigest. Production maps the legacy Vinted proxy URL to the app host. Keep QUENYA_VINTED_PROXY_KEY consistent across tasks.

The source migration steps below are historical. Do not repeat a restore over production.

# London migration

Start with the [release gates](../../docs/aws-migration.md). The default data phase creates no running tasks or public application endpoint. Deployment creates billable resources. Use the later phases below only after verifying the restore. Existing Vercel origins, VPS deployment, signup settings, model providers and image policies stay in place.

## Establish the source

1. Record the running VPS image/release, worker, active systemd timers, job backlog, image store, cache mounts and scraper hosts. Check both Vercel rewrite sets and the installed iOS build. Confirm the live database and schema before exporting. A healthy endpoint alone cannot identify its database.
2. Use Python 3.12+, boto3, psycopg 3 and matching PostgreSQL client tools. Set PGSERVICEFILE to a protected file outside Git with libpq services named quenya_source and quenya_target. Use separate restricted credentials via a password file. Use direct endpoints with sslmode=verify-full and the appropriate sslrootcert. Avoid transaction poolers. The source role needs complete read access including RLS tables and sequences. Never grant it write access for this job.
3. Run `python rehearsal.py inventory` from deploy/aws for version, extensions, estimated rows and table/index bytes. Confirm the deployed migration head separately. Check cross-schema dependencies, RLS, grants and external storage. Stop if this is SQLite or the schema differs. Measure peak load for a week. Verify credit expiry, eligible services, London quotas and restore space including index builds and temporary sort files. Require at least 30% headroom on the planned 100 GiB volume or resize before deploying.
4. Separately preserve any stopped scraper/out trees, including per-shop files, summaries and resume state. Compare a protected backup with `python compare_scrapes.py ORIGINAL COPY`. Do not import aggregate and per-shop batches twice. Inventory permitted Supabase/R2 objects by key, size, owner and content checksum. Verify private reads and deletion separately. Leave Vinted URLs on their source CDN. Keep existing storage available until all checks pass.

## Build and validate

From this directory use Node 22, npm ci --ignore-scripts, npm test and npm run synth. Use python release.py rehearsal build on a Docker host to build and smoke test locally without AWS credentials. Run python -m unittest -v test_rehearsal with initdb, pg_ctl, pg_dump and pg_restore on PATH as an unprivileged user. The tests create a disposable local cluster with synthetic data. They do not exercise RDS or pgvector.

In an approved, bootstrapped staging account, check the AWS profile and account, then review the diff before deployment. Use PostgreSQL 17.11 to match the verified source and pgvector 0.8.2. The optional Session Manager host has no inbound rules. Restrict session access to the migration operator and the approved port forward.

~~~sh
npx cdk diff -c postgres=17.11 -c tunnel=yes --parameters BudgetEmail="$BUDGET_EMAIL"
npx cdk deploy -c postgres=17.11 -c tunnel=yes --parameters BudgetEmail="$BUDGET_EMAIL"
~~~

For a console deployment without CDK bootstrap, run `node console.js data yes 17.11` and upload `cdk.out/QuenyaRehearsal.console.json` to CloudFormation in London as QuenyaRehearsal. Enable termination protection. Supply BudgetEmail, the Identity Center instance ARN as DirectoryInstance and the verified deployment user's ID as OperatorId. The template includes the CDK default security group provider and assigns QuenyaRehearsalOperator. It waits for budget and access creation before starting RDS. Verify stack completion and use a fresh Identity Center session. This role can transfer data and images, read the rehearsal database secret and write rehearsal settings. Use the authorized console administrator for stack updates and migration task launch. Keep using the console template on this stack to preserve the assignment. For later phases replace data with prepare or api, review the change set and retain the same inputs. The rehearsal stack rejects the live phase.

For a separate production stack, generate `cdk.out/QuenyaProduction.console.json` with `node console.js data yes 17.11 production`. Use QuenyaProduction in London with termination protection and the authorized operator identity. Verify the dedicated QuenyaProductionOperator assignment, production settings secret and production bucket. Never apply this template over rehearsal. Advance through prepare and api with the same production argument. This leaves the worker at zero and all schedules disabled. Only after confirming the VPS drain, fresh export, reconciliation and release gates, use `node console.js live no 17.11 production vps-drained`. Review the change set before applying. This final command also removes the temporary tunnel.

The budget covers gross account spend excluding credits and refunds. Check for existing alerts first. It cannot cap costs. Remove the tunnel after use by redeploying with the same major and without tunnel=yes. Termination and database deletion protection are enabled. Arrange a teardown date and snapshot retention with the owner before starting.

Use AWS-StartPortForwardingSessionToRemoteHost with TunnelId, Endpoint, remote 5432 and local 15432. For the target service use host=actual-RDS-endpoint, hostaddr=127.0.0.1, port=15432 and dbname=quenya_rehearsal. Keep certificate verification on. Check that both source extensions are in extensions and that their versions are compatible. Stop on differences. Use the generated administrator secret only to run bootstrap.sql via psql on the empty target. Set the prompted quenya_app password in the application secret and the protected target service credential file. Restore as the restricted owner. Review schema definitions and archive contents before trusting a dump. Owners and ACLs are intentionally excluded.

### Testing a smaller runtime image

From deploy/aws use `docker build --platform linux/amd64 --network none --build-arg SOURCE_IMAGE=LOCAL_TAG -f Runtime.Dockerfile -t quenya-runtime:check .` with a locally verified Debian Trixie API image. The final stage contains the app, model dependencies, Cursor CLI, shell utilities and selected Debian libraries with their package inventory. Never build from a running container or a cache containing user data. Compare the Python imports, CLI version, readiness, authenticated and unauthenticated probes, and registry findings before selecting the digest. Keep the original build for comparison.

## Reconcile before any application writes

Use a new directory on an encrypted volume outside Git. Protect the archive and manifest together. Keep private data out of logs and remove rehearsal copies per retention policy.

~~~sh
python rehearsal.py export "$NEW_DIRECTORY"
python rehearsal.py restore "$NEW_DIRECTORY"
python rehearsal.py verify "$NEW_DIRECTORY"
~~~

Record the separate pg_dump and pg_restore durations and each command's total time. The totals already include the database tools. For the maintenance rehearsal, time the entire interval from pausing writers through media reconciliation and smoke checks, including transfer and any retries.

Run pg_restore inside the London VPC. The [timed comparison](rehearsal-results.md#direct-london-restore-30-december-utc) measured 126 seconds including reconciliation. Prepare the disposable runner before freezing writes. Transfer only the encrypted, compressed archive to private temporary storage. Keep the original backup key on the source side and re-encrypt the copy for a fresh recipient generated on the runner. Check the original checksum, use verified TLS to RDS and run the restore with a restricted login. Remove the transfer copy, runner and temporary permissions after verification. Only the isolated rehearsal database is disposable. Preserve the production target and source backups.

Export uses one shared snapshot for pg_dump and full row checksums. Each table is scanned twice. The checksum query timeout is eight minutes per table within the read-only transaction. Run off peak and watch I/O, temp space and transaction age. Sequence changes are outside MVCC. Pause writers and drain claims for an authoritative comparison. Restore requires an absent quenya schema and runs in one transaction. Verification follows commit. Quarantine the target on any difference. Compare IDs, source distribution, embeddings and nearest-neighbour results, saved swipes, private photo access, job history and account boundaries. Reconcile before applying any pending migrations through 0012_wardrobe with backend/app/migrate.py against staging only. Run python -m app.migrate --check from backend against that same target.

Keep real workers, paid calls and imports disabled in rehearsal. Before cutover complete the ECS, ALB, media and load tests in the plan. Keep one writer and one set of schedules. Before new writes revert routing on failure. After writes roll back to a compatible app against RDS. Never restart the stale source as writer.

## Release sequence

Use the same stage, PostgreSQL major, region, account and tunnel setting throughout a deployment. Omitting phase selects data and can remove an existing service. Inspect every change set. The rehearsal and production stacks have independent databases, buckets, repositories and budgets. Account-level budget notifications may duplicate if both use the same account. The planned production cost excludes this overlap.

| CDK context | Effect |
| --- | --- |
| -c phase=data | Network, RDS, S3, empty immutable ECR repo, budget, optional tunnel |
| -c phase=prepare | Adds cluster, migration task, logs and operations alerts. No application tasks run automatically |
| -c phase=api | Adds TLS load balancer and API. Zero workers. Four disabled schedules |
| -c phase=live -c writers=vps-drained | Production only. Starts one worker and enables LV, Vinted, retail and queued upload deletion schedules |

1. Choose -c stage=rehearsal or -c stage=production. Use production only after passing the rehearsal. For production the target service is quenya_live_target and database is quenya_live. After the approved maintenance freeze, stop timers, drain workers and prevent all old writes. Make a fresh export and use --fresh-production-target only on restore and verify. A live database cannot be overwritten. Run deletions.sql with psql as quenya_app after checksum reconciliation. This queues upload keys transactionally for removal on the daily upload deletion run. Catalogue and telemetry cleanup remain disabled unless the existing schedule has been confirmed with -c retention=confirmed. Do not use a bucket shared with another environment.
2. For S3 migration set QUENYA_S3_BUCKET to the MediaBucket output and use the original image provider, retail persistence setting and read-only source keys in the local migration environment. From backend run python -m scripts.aws_copy_media --copy and repeat without --copy to verify. Append --production on both for the final target. Grant temporary operator access only to the selected bucket and prefixes, including ListBucket to distinguish missing keys. Stop on unsupported paths or missing uploads. Preserve any local files separately. Never enable retail persistence just to copy more images. Check source counts and review excluded keys. Avoid media writes or deletes during transfer. Keep private photo bytes in PostgreSQL. No source deletion is automated.
3. Create a dedicated regional Secrets Manager JSON secret with string values. DB_PASSWORD is the quenya_app password, RDS_CA_PEM is the trusted London RDS certificate bundle with real line breaks and ORIGIN_TOKEN is a random 32–128 character base64url value. Include the confirmed VPS application settings from ../vps/quenya.env.example, preserving provider IDs, model checksums, limits, mail, CORS, proxy and app URL. Select QUENYA_IMAGE_STORE=s3 only after verification. Do not include database URLs, AWS credentials, QUENYA_S3_BUCKET, QUENYA_RELEASE, QUENYA_JOB_RUNNER, QUENYA_AUTO_MIGRATE, QUENYA_DB_POOL_MAX or QUENYA_OPEN_SIGNUP. The task supplies these settings. Use isolated staging credentials, no live mail or paid providers on shadow tests. Redeploy tasks after secret changes.
4. From deploy/aws run python release.py rehearsal publish --account ACCOUNT_ID --tag UNIQUE_RELEASE with an authenticated profile and Docker engine. Substitute production for the final deployment. The build uses the existing VPS dependency set because runtime tagging also imports the image encoder. It excludes local data and runs an offline import check before pushing. Check ECR findings and confirm versions. Promote the tested digest between repositories for production instead of rebuilding if dependencies differ. Retain a prior compatible release.
5. Deploy prepare with the account's budget email, full settings ARN and digest. Confirm the SNS subscription. Use python release.py rehearsal migrate --account ACCOUNT_ID once, then verify the migration head, ownership, vector search and ANALYZE the restored tables. Example commands below use the rehearsal defaults and assume PostgreSQL 17. Keep the tunnel only during administration.

~~~sh
npx cdk deploy -c stage=rehearsal -c phase=prepare -c postgres=17.11 -c tunnel=yes --parameters BudgetEmail="$BUDGET_EMAIL" --parameters ImageDigest="$DIGEST" --parameters SettingsArn="$SETTINGS_ARN"
python release.py rehearsal migrate --account "$ACCOUNT_ID"
npx cdk deploy -c stage=rehearsal -c phase=api -c postgres=17.11 -c tunnel=yes --parameters BudgetEmail="$BUDGET_EMAIL" --parameters ImageDigest="$DIGEST" --parameters SettingsArn="$SETTINGS_ARN" --parameters CertificateArn="$ACM_ARN"
~~~

6. Use a London ACM certificate for the new origin hostname and point that hostname to LoadBalancer. Smoke test /api/live and /api/ready. Direct access to /api/health without the origin header must return 403. Set server-only QUENYA_AWS_ORIGIN to the HTTPS origin and QUENYA_ORIGIN_TOKEN to the matching token in each Vercel environment. Both sites include middleware.js in source control. After changing origin.mjs or the matchers, regenerate each file in a temporary directory containing only the corresponding vercel.json with `node routes.mjs SITE DIRECTORY`, copy it back to the site and run `npm test` in deploy/aws. Use separate origin credentials for protected previews. Test external redirects, uploads, streaming, authentication, client IP, cookies, CORS, waitlist, featured outfits, deep links, private responses and iOS. Ensure the Vinted egress proxy still uses its existing independent deployment. Do not switch either production project before both previews pass.
7. Apply the load, failover and restore gates in the release plan, including two-account isolation and provider failure drills. On synthetic rehearsal data only, run a controlled worker and one import task manually using JobsGroup and TaskSubnets. Do not let a rehearsal worker consume copied real jobs. The source has no systemd retention timer. Keep the proposed 05:30 UTC retention job disabled unless separately approved with -c retention=confirmed. Drain the private upload deletion queue independently when retention is disabled. Reconcile any interrupted paid jobs before retrying. Daily retention preserves the existing VPS cleanup behaviour. Run the final production steps with both web projects in maintenance. Check zero old writers before promoting both routes and deploying live. Keep old hosting available for a week. After the first new write, use the previous compatible image against RDS for rollback. Never route writes to a stale database.

CloudWatch alerts cover database space and CPU, API errors and health, memory, queue backlog and worker silence, schedule delivery, failed exits and stale completion markers. Completion measures process exit, so also inspect import summaries for empty or partial results. Keep one worker until queue and vendor measurements justify additional concurrency.
