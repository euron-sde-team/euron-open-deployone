package docker

import (
	"bytes"
	"encoding/binary"
	"testing"
)

func frame(stream byte, text string) []byte {
	h := make([]byte, 8)
	h[0] = stream
	binary.BigEndian.PutUint32(h[4:], uint32(len(text))) //nolint:gosec // test frames are tiny
	return append(h, text...)
}

func TestDemuxSplitsStreamsAndLines(t *testing.T) {
	var buf bytes.Buffer
	buf.Write(frame(1, "2026-11-18T05:00:00.000000000Z hello\n2026-11-18T05:00:01.000000000Z wor"))
	buf.Write(frame(2, "2026-11-18T05:00:02.000000000Z oops\n"))
	buf.Write(frame(1, "ld\n"))
	var got []LogLine
	if err := Demux(&buf, func(l LogLine) { got = append(got, l) }); err != nil {
		t.Fatal(err)
	}
	if len(got) != 3 || got[0].Text != "hello" || got[1].Stream != "stderr" || got[1].Text != "oops" || got[2].Text != "world" {
		t.Fatalf("%+v", got)
	}
	if got[0].TS.Second() != 0 || got[1].TS.Second() != 2 {
		t.Fatalf("timestamps %+v", got)
	}
}

func TestDemuxRefusesHugeFrames(t *testing.T) {
	h := make([]byte, 8)
	h[0] = 1
	binary.BigEndian.PutUint32(h[4:], 64<<20)
	if err := Demux(bytes.NewReader(h), func(LogLine) {}); err == nil {
		t.Fatal("accepted a 64 MB frame")
	}
}
