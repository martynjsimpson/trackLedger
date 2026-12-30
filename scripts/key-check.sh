#!/bin/sh
# Prints the key that keyfinder-cli finds in 40 s of generated A minor chords: "Am".
# Run inside the backend image, which has both programs; the workflows pipe it in.
ffmpeg -nostdin -v error -f lavfi -i 'aevalsrc=0.15*(sin(2*PI*t*if(lt(mod(t\,8)\,2)\,220\,if(lt(mod(t\,8)\,4)\,146.83\,if(lt(mod(t\,8)\,6)\,164.81\,220))))+sin(2*PI*t*if(lt(mod(t\,8)\,2)\,261.63\,if(lt(mod(t\,8)\,4)\,174.61\,if(lt(mod(t\,8)\,6)\,207.65\,261.63))))+sin(2*PI*t*if(lt(mod(t\,8)\,2)\,329.63\,if(lt(mod(t\,8)\,4)\,220\,if(lt(mod(t\,8)\,6)\,246.94\,329.63))))):s=11025:d=40' -ac 1 -c:a pcm_s16le -f wav pipe:1 | keyfinder-cli pipe:0
