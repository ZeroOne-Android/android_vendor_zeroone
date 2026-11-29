# Increase ZeroOne Version with each major release.
ZEROONE_VERSION := 17
DERPFEST_VERSION := $(ZEROONE_VERSION)

ZEROONE_BUILD_DATE := $(shell date -u +%Y%m%d)
DERPFEST_BUILD_DATE := $(ZEROONE_BUILD_DATE)

# Allow ZEROONE_BUILD_TYPE / DERPFEST_BUILD_TYPE from the environment, default to Community
ifdef ZEROONE_BUILD_TYPE
  DERPFEST_BUILD_TYPE := $(strip $(ZEROONE_BUILD_TYPE))
else ifdef DERPFEST_BUILD_TYPE
  DERPFEST_BUILD_TYPE := $(strip $(DERPFEST_BUILD_TYPE))
else
  DERPFEST_BUILD_TYPE := Community
endif

# Build variant
ifeq ($(DERPFEST_BETA),false)
    DERPFEST_BUILD_VARIANT = Beta
else
    DERPFEST_BUILD_VARIANT = Stable
endif

# Internal version
LINEAGE_VERSION := ZeroOne-v$(ZEROONE_VERSION)-$(shell date +%Y%m%d)-$(LINEAGE_BUILD)-$(DERPFEST_BUILD_TYPE)-$(DERPFEST_BUILD_VARIANT)

# Display version
LINEAGE_DISPLAY_VERSION := ZeroOne-v$(ZEROONE_VERSION)-$(LINEAGE_BUILD)

# ZeroOne version properties (with ro.derpfest.* retained for upstream compatibility)
PRODUCT_PRODUCT_PROPERTIES += \
    ro.zeroone.version=$(ZEROONE_VERSION) \
    ro.zeroone.display.version=$(LINEAGE_DISPLAY_VERSION) \
    ro.zeroone.build.version=$(LINEAGE_VERSION) \
    ro.zeroone.build.variant=$(DERPFEST_BUILD_VARIANT) \
    ro.zeroone.releasetype=$(DERPFEST_BUILD_TYPE) \
    ro.derpfest.version=$(DERPFEST_VERSION) \
    ro.derpfest.display.version=$(LINEAGE_DISPLAY_VERSION) \
    ro.derpfest.build.version=$(LINEAGE_VERSION) \
    ro.derpfest.build.variant=$(DERPFEST_BUILD_VARIANT) \
    ro.derpfest.releasetype=$(DERPFEST_BUILD_TYPE)
