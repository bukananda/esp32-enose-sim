CC       = gcc
CXX      = g++
INC      = -I../../esp_idf_sim/include
CFLAGS   = -O2 -Wall -Wextra -Werror -fPIC $(INC)
CXXFLAGS = -O2 -std=c++17 -Wall -Wextra -Werror -fPIC $(INC)
LDFLAGS  = -shared -lpthread -lm
TARGET   = libst7796s_fw.so

all: $(TARGET)

cat_image.h: ../../image/cat.jpg gen_cat_header.py
	python3 gen_cat_header.py

nyan_video.h: ../../videos/nyan_cat.mp4 gen_nyan_header.py
	python3 gen_nyan_header.py

$(TARGET): st7796s_test.ino cat_image.h nyan_video.h ../../esp_idf_sim/src/arduino_main.cpp ../../esp_idf_sim/src/esp_idf_sim_runtime.c
	$(CC) $(CFLAGS) -c ../../esp_idf_sim/src/esp_idf_sim_runtime.c -o esp_idf_sim_runtime.o
	$(CXX) $(CXXFLAGS) -c ../../esp_idf_sim/src/arduino_main.cpp -o arduino_main.o
	$(CXX) $(CXXFLAGS) -x c++ -c st7796s_test.ino -o st7796s_test.o
	$(CXX) st7796s_test.o arduino_main.o esp_idf_sim_runtime.o $(LDFLAGS) -o $(TARGET)

clean:
	rm -f st7796s_test.o arduino_main.o esp_idf_sim_runtime.o $(TARGET)

.PHONY: all clean
