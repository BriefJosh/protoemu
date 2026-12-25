# make -j3        needs: pip install -r requirements.txt
# One process per design: two processes started with -f delete each other's status file.
SBY ?= yowasp-sby --yosys yowasp-yosys --smtbmc yowasp-yosys-smtbmc --witness yowasp-yosys-witness
DESIGNS = pins fifo core
JOBS = $(foreach m,$(DESIGNS),$(m)_prove $(m)_cover)
.PHONY: all $(DESIGNS) $(JOBS)
all: $(DESIGNS)
$(DESIGNS):
	$(SBY) -f $@.sby
$(JOBS):
	$(SBY) -f $(firstword $(subst _, ,$@)).sby $(lastword $(subst _, ,$@))
