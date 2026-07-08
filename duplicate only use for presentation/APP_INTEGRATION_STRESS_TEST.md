# App Integration Stress Test

Status: **PASS**

Checks passed: 21
Failures: 0
Warnings: 1

## Warnings

- Model warnings are present and should be shown in UI

## Passed Checks

- Decay model fitted outputs are available
- volume plan payload is JSON serialisable
- Volume Planning exposes every fitted segment
- Volume Planning flags competitor-derived segments
- impact baseline payload is JSON serialisable
- Impact baseline uses competitive decay model
- Impact baseline has positive projected units
- Impact baseline exposes McLaren dealers
- remove New Forest scenario is JSON serialisable
- Removal scenario uses competitive decay model
- Removing McLaren New Forest gives that dealer a negative delta
- Removing a dealer does not increase total projected volume
- Removing a dealer applies closure-friction recapture loss
- remove Hatfield Manchester Leeds scenario is JSON serialisable
- Removing Hatfield, Manchester and Leeds creates a material network loss
- Major closure scenario applies material closure friction
- Unknown removed dealer code does not change scenario volume
- Removing every McLaren dealer leaves zero projected network volume
- add West London scenario is JSON serialisable
- Adding West London captures positive projected volume
- Adding a dealer does not reduce total projected volume
