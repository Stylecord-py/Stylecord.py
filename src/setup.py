from pathlib import Path
from setuptools import setup, find_packages, Extension
from Cython.Build import cythonize

BLACK_LIST = {
    Path("stylecord/gateway/geteway.pyx")
}
extensions = [
    Extension(
        ".".join(path.with_suffix("").parts),
        [str(path)]
    )
    for path in sorted(Path("stylecord").rglob("*.pyx"))
    if path not in BLACK_LIST
]

#===| CONSTRUCT AND SETUP |===#
setup(
    name="stylecord.py",
    version="1.0.0b2",
    description="A Discord library focused on balancing simplicity, ease of use, and performance.",
    long_description=open("docs/README.md").read(),
    long_description_content_type="text/markdown",
    url="https://www.github.com/Manofox-br/Stylecord.py",
    author="Manofox-br",
    license="GNU",

	packages=find_packages(include=[
        "stylecord",
        "stylecord.*",
        "stylecord._utils",
        "stylecord._utils.*",
        "stylecord.exceptions",
        "stylecord.exceptions.*",
        "stylecord.ext",
        "stylecord.ext.*"
    ]),
    ext_modules=cythonize(
        extensions,
        compiler_directives={
            "language_level": "3",
            "boundscheck": False,
            "wraparound": False,
            "cdivision": True,
        },
    ),
    package_data={"stylecord._utils": ["*.so"  "*.py"]},
    include_package_data=True,
    
    python_requires=">=3.10",
    #install_requires=libs,
    #extras_require=extra_libs
)