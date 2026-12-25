# make -j6        needs: pip install -r requirements.txt
SBY ?= yowasp-sby --yosys yowasp-yosys --smtbmc yowasp-yosys-smtbmc --witness yowasp-yosys-witness
JOBS = $(foreach m,pins fifo core,$(m)_prove $(m)_cover)
.PHONY: all $(JOBS)
all: $(JOBS)
$(JOBS):
	$(SBY) -f $(firstword $(subst _, ,$@)).sby $(lastword $(subst _, ,$@))
