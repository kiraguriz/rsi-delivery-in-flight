"""Explicit existing external-disk VM/context; never infer it from shell defaults."""
ENV = {
    'LIMA_HOME': '/Volumes/Apple/ResearchRuntime/tb2-lima',
    'DOCKER_CONFIG': '/Volumes/Apple/ResearchRuntime/terminal-bench-v1/docker-config',
    'DOCKER_CONTEXT': 'colima-tb2',
    'DOCKER_DEFAULT_PLATFORM': 'linux/amd64',
    'PYTHONDONTWRITEBYTECODE': '1',
    'PATH': '/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin',
}
