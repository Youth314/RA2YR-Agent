cmake_minimum_required(VERSION 3.16)
project(native_engine_log_test LANGUAGES CXX)
find_package(Threads REQUIRED)
add_executable(native_engine_log_test
  native_log_test.cpp
  ../../vendor/ra2yrcpp/src/native_log.cpp)
target_include_directories(native_engine_log_test PRIVATE ../../vendor/ra2yrcpp/src)
target_compile_features(native_engine_log_test PRIVATE cxx_std_17)
target_link_libraries(native_engine_log_test PRIVATE Threads::Threads)
if(NOT MSVC)
  target_compile_options(native_engine_log_test PRIVATE -Wall -Wextra -Werror)
endif()
