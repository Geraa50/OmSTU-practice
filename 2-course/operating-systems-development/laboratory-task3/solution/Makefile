PYTHON ?= python3
CC ?= cc
CROSS_COMPILE ?= arm-linux-gnueabi-
CFLAGS ?= -O2 -std=c11 -Wall -Wextra -Werror -pedantic

.PHONY: host arm test preflight fetch busybox kernel uboot image audit

host: build/kernel-info-host
arm: build/kernel-info-arm

build/kernel-info-host: src/kernel-info.c
	$(PYTHON) scripts/check_output.py build/kernel-info-host
	$(CC) $(CFLAGS) $< -o $@

build/kernel-info-arm: src/kernel-info.c
	$(PYTHON) scripts/check_output.py build/kernel-info-arm
	$(CROSS_COMPILE)gcc $(CFLAGS) -march=armv5te -marm -mfloat-abi=soft -static $< -o $@

test: host
	$(PYTHON) -m unittest discover -s tests -v

preflight fetch busybox kernel uboot image audit:
	$(PYTHON) scripts/lab.py $@
