#!/usr/bin/env bash
# List IOMMU groups. Each 1070 (and its audio function) should be in a
# group with nothing else that the host needs.
shopt -s nullglob
for g in /sys/kernel/iommu_groups/*; do
  echo "IOMMU group ${g##*/}:"
  for d in "$g"/devices/*; do
    echo -e "\t$(lspci -nns "${d##*/}")"
  done
done
