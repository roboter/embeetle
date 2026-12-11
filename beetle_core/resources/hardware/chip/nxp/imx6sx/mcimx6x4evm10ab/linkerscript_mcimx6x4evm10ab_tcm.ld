/*
** ###################################################################
**     Processor:           MCIMX6X4EVM10AB (i.MX 6SoloX Cortex-M4)
**     Compiler:            GNU C Compiler
**
**     Abstract:
**         Linker file for the GNU C Compiler targeting i.MX 6SoloX Cortex-M4
**         DDR_M4 (0x84000000) + TCMU (0x20000000), matching UDOO Neo
**         udooneo-m4uploader / udooneo-m4load layout.
**
**     SPDX-License-Identifier: BSD-3-Clause
** ###################################################################
*/

/* Entry Point */
ENTRY(Reset_Handler)

HEAP_SIZE  = DEFINED(__heap_size__)  ? __heap_size__  : 0x0400;
STACK_SIZE = DEFINED(__stack_size__) ? __stack_size__ : 0x0400;

/* Specify the memory areas */
MEMORY
{
  DDR_M4 (rx)  : ORIGIN = 0x84000000, LENGTH = 512K
  TCMU   (rwx) : ORIGIN = 0x20000000, LENGTH = 32K
}

_estack = ORIGIN(TCMU) + LENGTH(TCMU);

/* Define output sections */
SECTIONS
{
  .vectors :
  {
    __VECTOR_TABLE = .;
    . = ALIGN(4);
    KEEP(*(.vectors))
    KEEP(*(.isr_vector))
    . = ALIGN(4);
  } > DDR_M4

  .text :
  {
    . = ALIGN(4);
    *(.text*)
    *(.rodata*)
    KEEP(*(.init))
    KEEP(*(.fini))
    . = ALIGN(4);
    _etext = .;
  } > DDR_M4

  .ARM.extab :
  {
    *(.ARM.extab* .gnu.linkonce.armextab.*)
  } > DDR_M4

  .ARM.exidx :
  {
    __exidx_start = .;
    *(.ARM.exidx*)
    __exidx_end = .;
  } > DDR_M4

  _sidata = LOADADDR(.data);
  __DATA_ROM = _sidata;

  .data :
  {
    . = ALIGN(4);
    _sdata = .;
    __DATA_RAM = .;
    *(.data*)
    . = ALIGN(4);
    _edata = .;
  } > TCMU AT > DDR_M4

  __DATA_END = __DATA_ROM + (_edata - _sdata);

  .bss (NOLOAD) :
  {
    . = ALIGN(4);
    _sbss = .;
    __START_BSS = .;
    __bss_start__ = .;
    *(.bss*)
    *(COMMON)
    . = ALIGN(4);
    _ebss = .;
    __END_BSS = .;
    __bss_end__ = .;
    __end__ = .;
    PROVIDE(end = .);
  } > TCMU

  __StackTop   = ORIGIN(TCMU) + LENGTH(TCMU);
  __StackLimit = __StackTop - STACK_SIZE;
  PROVIDE(__stack = __StackTop);
}
