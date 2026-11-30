# Neovim/CLI build of the CubeIDE project. CubeIDE ignores this file; .cproject stays the reference.
# Flags mirror .cproject (Debug config). If someone changes defines/includes there, update here too.
cmake_minimum_required(VERSION 3.22)

set(CMAKE_SYSTEM_NAME Generic)
set(CMAKE_SYSTEM_PROCESSOR arm)
set(CMAKE_C_COMPILER arm-none-eabi-gcc)
set(CMAKE_ASM_COMPILER arm-none-eabi-gcc)
set(CMAKE_TRY_COMPILE_TARGET_TYPE STATIC_LIBRARY)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

project(EchoLink C ASM)

set(P ${CMAKE_SOURCE_DIR}/STM32CubeIDE/EchoLink)

# CONFIGURE_DEPENDS: new files from CubeMX or Core/Src/Drivers get picked up without re-running cmake
file(GLOB_RECURSE SOURCES CONFIGURE_DEPENDS
  ${P}/Core/Src/*.c
  ${P}/Core/LoraComm/*.c
  ${P}/Core/Startup/*.s
  ${P}/Drivers/STM32L4xx_HAL_Driver/Src/*.c
  ${P}/Middlewares/*.c
)

add_executable(EchoLink.elf ${SOURCES})

target_compile_definitions(EchoLink.elf PRIVATE DEBUG USE_HAL_DRIVER STM32L433xx)
target_include_directories(EchoLink.elf PRIVATE
  ${P}/Core/Inc
  ${P}/Drivers/STM32L4xx_HAL_Driver/Inc
  ${P}/Drivers/STM32L4xx_HAL_Driver/Inc/Legacy
  ${P}/Drivers/CMSIS/Device/ST/STM32L4xx/Include
  ${P}/Drivers/CMSIS/Include
  ${P}/Middlewares/Third_Party/FreeRTOS/Source/include
  ${P}/Middlewares/Third_Party/FreeRTOS/Source/CMSIS_RTOS_V2
  ${P}/Middlewares/Third_Party/FreeRTOS/Source/portable/GCC/ARM_CM4F
)

set(MCU -mcpu=cortex-m4 -mthumb -mfpu=fpv4-sp-d16 -mfloat-abi=hard)
target_compile_options(EchoLink.elf PRIVATE ${MCU} -Og -g3 -Wall -ffunction-sections -fdata-sections --specs=nano.specs)
target_link_options(EchoLink.elf PRIVATE ${MCU}
  -T${P}/STM32L433CCTX_FLASH.ld
  --specs=nano.specs --specs=nosys.specs
  -Wl,--gc-sections -Wl,-Map=EchoLink.map -Wl,--print-memory-usage
)

add_custom_command(TARGET EchoLink.elf POST_BUILD
  COMMAND arm-none-eabi-objcopy -O ihex EchoLink.elf EchoLink.hex
  COMMAND arm-none-eabi-objcopy -O binary EchoLink.elf EchoLink.bin
)
