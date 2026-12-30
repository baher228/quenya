"""Publish an immutable image or run the single ECS schema task on a deployed stack."""

import argparse
import base64
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import boto3

ROOT = Path(__file__).resolve().parents[2]


def context(folder):
    # The existing VPS image has both encoders and the provider CLI. Never send
    # local databases, uploads, dotenv files or repository history to Docker.
    for name in ("app", "seeds"):
        shutil.copytree(
            ROOT / "backend" / name,
            folder / "backend" / name,
            ignore=shutil.ignore_patterns("__pycache__", ".env*", "*.pyc"),
        )
    shutil.copyfile(ROOT / "backend/pyproject.toml", folder / "backend/pyproject.toml")
    shutil.copyfile(ROOT / "deploy/vps/Dockerfile", folder / "Dockerfile")


def build(image):
    with tempfile.TemporaryDirectory() as work:
        folder = Path(work)
        context(folder)
        subprocess.run(
            ["docker", "build", "--platform", "linux/amd64", "-t", image, work],
            check=True,
        )
        subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "--network=none",
                image,
                "python",
                "-c",
                "from app import aws_runtime, main, worker, ingest",
            ],
            check=True,
        )


def publish(session, outputs, tag):
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,99}", tag):
        raise ValueError("Invalid release tag")
    repo = outputs["Repository"]
    registry, name = repo.split("/", 1)
    image = f"{repo}:{tag}"
    ecr = session.client("ecr")
    build(image)
    auth = ecr.get_authorization_token()["authorizationData"][0]
    if auth["proxyEndpoint"] != "https://" + registry:
        raise ValueError("Unexpected ECR registry")
    password = base64.b64decode(auth["authorizationToken"]).split(b":", 1)[1]
    with tempfile.TemporaryDirectory() as config:
        cmd = ["docker", "--config", config]
        subprocess.run(
            cmd + ["login", "-u", "AWS", "--password-stdin", registry],
            input=password,
            check=True,
        )
        subprocess.run(cmd + ["push", image], check=True)
    detail = ecr.describe_images(repositoryName=name, imageIds=[{"imageTag": tag}])
    print("ImageDigest", detail["imageDetails"][0]["imageDigest"])


def migrate(session, outputs):
    ecs = session.client("ecs")
    cluster = outputs["ClusterName"]
    result = ecs.run_task(
        cluster=cluster,
        taskDefinition=outputs["MigrationArn"],
        launchType="FARGATE",
        count=1,
        networkConfiguration={
            "awsvpcConfiguration": {
                "assignPublicIp": "ENABLED",
                "securityGroups": [outputs["JobsGroup"]],
                "subnets": outputs["TaskSubnets"].split(","),
            }
        },
    )
    if result.get("failures") or len(result.get("tasks", [])) != 1:
        raise RuntimeError("Migration did not start")
    task = result["tasks"][0]["taskArn"]
    print("Waiting for", task)
    ecs.get_waiter("tasks_stopped").wait(
        cluster=cluster, tasks=[task], WaiterConfig={"Delay": 10, "MaxAttempts": 180}
    )
    stopped = ecs.describe_tasks(cluster=cluster, tasks=[task])["tasks"][0]
    if not stopped.get("containers") or any(
        c.get("exitCode") != 0 for c in stopped["containers"]
    ):
        raise RuntimeError(
            "Migration failed. Inspect ECS and CloudWatch before proceeding"
        )
    print("Migration exited successfully")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=["rehearsal", "production"])
    parser.add_argument("action", choices=["build", "publish", "migrate"])
    parser.add_argument("--tag", default="")
    parser.add_argument("--account")
    args = parser.parse_args()
    if args.action == "build":
        build("quenya-aws:local")
        raise SystemExit(0)
    if not args.account:
        parser.error("--account required for an AWS operation")
    aws = boto3.Session(region_name="eu-west-2")
    if aws.client("sts").get_caller_identity()["Account"] != args.account:
        parser.error("AWS account mismatch")
    stack = aws.client("cloudformation").describe_stacks(
        StackName="Quenya" + args.stage.title()
    )["Stacks"][0]
    values = {entry["OutputKey"]: entry["OutputValue"] for entry in stack["Outputs"]}
    if args.action == "publish":
        publish(aws, values, args.tag)
    else:
        migrate(aws, values)
