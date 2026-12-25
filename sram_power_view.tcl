# Build the scratch design for Project.SramIRDropReport (librelane_plugin_sram_power_check.py).
# VIEW_LEFS: LEF files, technology first. VIEW_DEF: the finished layout. VIEW_ODB: the scratch database to write.
source $::env(_TCL_ENV_IN)    ;# LibreLane passes its settings in this file
foreach lef $::env(VIEW_LEFS) { read_lef $lef }
read_def $::env(VIEW_DEF)
foreach {macro layer count} $::env(VIEW_EXPECT) {
    set master [[ord::get_db] findMaster $macro]
    set found 0
    foreach box [$master getObstructions] {
        if {[[$box getTechLayer] getName] == $layer} { incr found }
    }
    if {$found != $count} {
        puts stderr "\[ERROR\] $macro has $found $layer obstructions in the scratch design, expected $count"
        exit 1
    }
}
write_db $::env(VIEW_ODB)
