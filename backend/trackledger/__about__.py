"""Single source of truth for the backend package version.

The root ``VERSION`` file is the deployment source of truth. CI asserts that it,
this value and the pushed release tag all agree, so there is one version and one
check that keeps the three in step.
"""

__version__ = "0.3.10"
