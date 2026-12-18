from setuptools import find_packages, setup

setup(
    name="content-production-studio",
    version="0.1.0",
    packages=find_packages(
        include=[
            "app*",
            "core*",
            "intelligence*",
            "providers*",
            "production*",
            "publishing*",
            "analytics*",
        ]
    ),
)
