import sys, select, argparse
from pathlib import Path
from setuptools import setup, find_packages, Extension
from Cython.Build import cythonize

extensions = [
    Extension(
        ".".join(path.with_suffix("").parts),
        [str(path)]
    )
    for path in sorted(Path("stylecord").rglob("*.pyx"))
]

#===| CONSTRUCT AND SETUP |===#
setup(
    name="stylecord.py",
    version="1.0.0-beta.1",
    description="A Discord library focused on balancing simplicity, ease of use, and performance.",
    long_description=open("docs/README.md").read(),
    long_description_content_type="text/markdown",
    url="https://www.github.com/Manofox-br/Stylecord.py",
    author="Manofox-br",
    #license="MIT",

	packages=find_packages(include=[
        "stylecord",
        "stylecord.*",
        "stylecord._utils",
        "stylecord._utils.*",
        "stylecord.errors",
        "stylecord.errors.*",
        "stylecord.ext",
        "stylecord.ext.*"
    ]),
    ext_modules=cythonize(
        extensions,
        compiler_directives={"language_level": "3"}
    ),
    package_data={"stylecord._utils": ["*.so"  "*.py"]},
    include_package_data=True,
    
    python_requires=">=3.14.6"
    #install_requires=libs,
    #extras_require=extra_libs
)