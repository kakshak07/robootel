cmake_minimum_required(VERSION 3.24)
project(robootel_consumer_test LANGUAGES CXX)

include(CTest)
set(CMAKE_DISABLE_FIND_PACKAGE_Python3 TRUE)
add_subdirectory(../../cpp robootel)

if(TARGET robootel_example)
  message(FATAL_ERROR "Embedded RoboOTel unexpectedly built its test executable")
endif()

add_executable(consumer ../../cpp/examples/mission.cpp)
target_link_libraries(consumer PRIVATE robootel::robootel)
add_test(NAME embedded_robootel COMMAND consumer)
