cmake_minimum_required(VERSION 3.16)
project(winproc CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
# The download must run without the Visual C++ redistributable.
set(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreaded")
if(MSVC)
  add_compile_options(/W4 /WX)
  add_compile_definitions(_CRT_SECURE_NO_WARNINGS)  # plain fopen keeps the file portable to MinGW
else()
  add_compile_options(-Wall -Wextra -Werror)
  add_link_options(-static)
endif()

add_executable(winproc winproc.cpp)
target_link_libraries(winproc psapi)
