cmake_minimum_required(VERSION 3.24)
project(robootel VERSION 0.1.0 LANGUAGES CXX)

find_package(nlohmann_json 3.12 QUIET)
if(NOT TARGET nlohmann_json::nlohmann_json)
  include(FetchContent)
  FetchContent_Declare(
    nlohmann_json
    URL https://codeload.github.com/nlohmann/json/tar.gz/refs/tags/v3.12.0
    URL_HASH SHA256=4b92eb0c06d10683f7447ce9406cb97cd4b453be18d7279320f7b2f025c10187
  )
  FetchContent_MakeAvailable(nlohmann_json)
endif()

add_library(robootel INTERFACE)
add_library(robootel::robootel ALIAS robootel)
target_include_directories(robootel INTERFACE "${CMAKE_CURRENT_SOURCE_DIR}/include")
target_compile_features(robootel INTERFACE cxx_std_17)
target_link_libraries(robootel INTERFACE nlohmann_json::nlohmann_json)

option(ROBOOTEL_BUILD_TESTING "Build RoboOTel's Python/C++ conformance tests" ${PROJECT_IS_TOP_LEVEL})
if(NOT ROBOOTEL_BUILD_TESTING)
  return()
endif()

include(CTest)
if(BUILD_TESTING)
  find_package(Python3 3.9 REQUIRED COMPONENTS Interpreter)
  add_executable(robootel_example examples/mission.cpp)
  target_link_libraries(robootel_example PRIVATE robootel::robootel)
  add_test(NAME robootel_cross_language
    COMMAND "${Python3_EXECUTABLE}" -B -m tests.cpp_contract "$<TARGET_FILE:robootel_example>")
  set_tests_properties(robootel_cross_language PROPERTIES
    WORKING_DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}/..")
endif()
