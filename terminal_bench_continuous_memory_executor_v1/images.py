"""Prepare only the frozen task images in the isolated tb2 Docker context."""
import concurrent.futures
import json
import os
import shutil
import subprocess
from .common import HERE, RUN_ROOT, save, utc
from .run import configure_environment


def prepare_images():
    configure_environment()
    manifest = json.loads((HERE/"TASK_MANIFEST.json").read_text())
    directory = RUN_ROOT/"image-preflight"
    directory.mkdir(parents=True, exist_ok=True)
    docker = "/opt/homebrew/bin/docker"
    active = subprocess.check_output([docker, "ps", "-q"], text=True).strip()
    if active:
        raise RuntimeError("Existing containers need ownership review")
    names = manifest["practice_task_ids"] + manifest["development_task_ids"]

    def one(name):
        if shutil.disk_usage(RUN_ROOT).free < 64*1024**3:
            raise RuntimeError("External disk reserve")
        image = manifest["tasks"][name]["environment"]["docker_image"]
        with (directory/f"{name}.log").open("w") as log:
            subprocess.run([docker, "pull", "--platform", "linux/amd64", image],
                           stdout=log, stderr=subprocess.STDOUT, check=True, timeout=900)
        result = json.loads(subprocess.check_output([docker, "image", "inspect", image]))[0]
        if (result["Os"], result["Architecture"]) != ("linux", "amd64"):
            raise RuntimeError("Unexpected image platform")
        receipt = {"task": name, "requested": image, "id": result["Id"],
                   "repo_digests": result["RepoDigests"], "size": result["Size"],
                   "os": result["Os"], "architecture": result["Architecture"]}
        save(directory/f"{name}.json", receipt)
        return receipt
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(one, names))
    save(HERE/"IMAGE_RECEIPT.json", {"utc": utc(), "images": results,
                                   "model_requests": 0, "benchmark_executions": 0})
    return results


def verify_images():
    configure_environment()
    frozen = json.loads((HERE/"IMAGE_RECEIPT.json").read_text())
    for image in frozen["images"]:
        actual = json.loads(subprocess.check_output(
            ["/opt/homebrew/bin/docker", "image", "inspect", image["requested"]]))[0]
        if actual["Id"] != image["id"]:
            raise RuntimeError("Frozen image tag changed: " + image["requested"])
    return len(frozen["images"])


if __name__ == "__main__":
    print(json.dumps({"images_ready": len(prepare_images())}))
