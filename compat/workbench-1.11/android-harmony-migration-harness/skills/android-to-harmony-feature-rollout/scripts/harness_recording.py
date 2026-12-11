"""Bounded recording adapters and finalized MP4 evidence validation."""
from pathlib import Path
import struct
import re
import subprocess

RECORDER = 'com.huawei.hmos.screenrecorder'
ABILITY = RECORDER + '.ServiceExtAbility'


def capture_pids(output):
    match = re.search(r'--ScreenCaptureServer--:?[ \t]*(.*?)------------------XCollieDfx', output, re.S)
    if not match:
        raise ValueError('Screen capture state unavailable; do not toggle system recorder')
    section = match[1].strip()
    rows = re.findall(r'-----#\d+: pid = ([1-9][0-9]*)-----', section)
    if re.sub(r'-----#\d+: pid = [1-9][0-9]*-----', '', section).strip():
        raise ValueError('Unknown screen capture state; do not toggle system recorder')
    return set(rows)


def export_media(run, filename, uri, remote, file):
    """Export one known recording without starting or stopping capture again."""
    try:
        run(['shell', 'mediatool', 'recv', uri, remote])
        run(['file', 'recv', remote, str(file)])
        return 'mediatool'
    except (ValueError, OSError, subprocess.SubprocessError) as export_error:
        query = run(['shell', 'mediatool', 'query', filename, '-p'])
        match = re.fullmatch(r'\s*find 1 result\s+path\s+(/storage/(?:cloud|media)/[0-9]+/files/(?:Photo|Video)/[A-Za-z0-9_./-]+\.mp4)\s*', query)
        if not match or '..' in Path(match[1]).parts:
            raise ValueError('Media URI export failed; original recording path is unavailable') from export_error
        source = match[1]
        size = run(['shell', 'stat', '-c', '%s', source]).strip()
        if not re.fullmatch(r'[0-9]+', size):
            raise ValueError('Media URI export failed; original recording size is unknown') from export_error
        if int(size) == 0:
            raise ValueError('System recorder created empty media (0 bytes); no video exists to export') from export_error
        try:
            run(['file', 'recv', source, str(file)])
        except (ValueError, OSError, subprocess.SubprocessError) as path_error:
            raise ValueError('Media URI and original path exports both failed; inspect recorded commands') from path_error
        return 'direct_path'


def record_video(runtime, record, output, key, seconds, run, save, sleep, clock):
    video = record['video'] = {'status': 'probing', 'requested_seconds': seconds, 'adapter_version': 2}
    save()
    owned_pid, stop_sent, started = None, False, False

    def state(cleanup=False):
        return capture_pids(run(['shell', 'hidumper', '-s', 'PlayerDistributedService'], cleanup=cleanup))

    def stop():
        nonlocal stop_sent
        active = state(cleanup=True)
        if not active:
            video['stop_confirmed'] = True
            return
        if active != {owned_pid}:
            raise ValueError('Recording owner changed; refusing to toggle another capture session')
        if stop_sent:
            raise ValueError('Stop outcome unknown; never toggle twice')
        stop_sent = True
        video['stop_requested'] = True
        save()
        run(['shell', 'aa', 'start', '-b', RECORDER, '-a', ABILITY], cleanup=True)
        until = clock() + 65
        while clock() < until:
            if not state(cleanup=True):
                video['stop_confirmed'] = True
                save()
                return
            sleep(1)
        raise ValueError('Recorder did not confirm stop')

    try:
        bundle = run(['shell', 'bm', 'dump', '-n', RECORDER])
        if ABILITY in bundle:
            video['backend'] = 'huawei_service'
            if state():
                video.update(status='busy', reason='An existing screen capture is active; it was not touched')
                return
            filename = 'harness-' + key[:32] + '.mp4'
            query = run(['shell', 'mediatool', 'query', filename, '-u'])
            if not re.fullmatch(r'\s*find 0 result\s*', query):
                raise ValueError('Recording filename already exists or media query unavailable')
            video.update(status='starting', display_name=filename)
            save()
            started = True
            run(['shell', 'aa', 'start', '-b', RECORDER, '-a', ABILITY,
                 '--ps', 'CustomizedFileName', filename])
            # Starting the ability may only show the phone authorization dialog.
            until = clock() + 15
            while clock() < until:
                active = state()
                pid = run(['shell', 'pidof', RECORDER]).strip()
                if re.fullmatch(r'[1-9][0-9]*', pid) and active == {pid}:
                    owned_pid = pid
                    break
                if active:
                    raise ValueError('Cannot identify ownership of new screen capture')
                sleep(.5)
            if not owned_pid:
                video.update(status='awaiting_authorization', reason='Recording has not started. Confirm the phone recording authorization; inspect and stop this pending session before recovery. Do not start another recording.')
                record['recording_uncertain'] = True
                return
            video.update(status='recording', recorder_pid=owned_pid)
            save()
            try:
                sleep(seconds)
            finally:
                stop()
            uri = None
            for _ in range(8):
                query = run(['shell', 'mediatool', 'query', filename, '-u'])
                matches = re.findall(r'file://media/Photo/[A-Za-z0-9_./-]+', query)
                if len(matches) == 1 and matches[0].endswith('/' + filename):
                    uri = matches[0]
                    break
                if matches:
                    raise ValueError('Media query returned ambiguous recording identity')
                sleep(.5)
            if not uri:
                raise ValueError('Stopped recording is not yet available in media library')
            video['media_uri'] = uri
            remote = '/data/local/tmp/harness-video-' + key + '.mp4'
            file = Path(output) / 'recording.mp4'
            video['export_backend'] = export_media(run, filename, uri, remote, file)
        else:
            capability = run(['shell', 'sh', '-c', 'command -v screenrecord || true']).strip()
            if capability != '/system/bin/screenrecord':
                video.update(status='unsupported', reason='Neither adapted hdc recording backend is available; this is not proof that the device cannot record')
                return
            video['backend'] = 'hdc_screenrecord'
            remote = '/data/local/tmp/harness-video-' + key + '.mp4'
            run(['shell', capability, '--time-limit', str(seconds), remote])
            file = Path(output) / 'recording.mp4'
            run(['file', 'recv', remote, str(file)])
        metadata = mp4_metadata(file)
        if metadata['duration_seconds'] < seconds * .8:
            raise ValueError('Recording ended before the requested observation interval')
        video.update(status='recorded', path=str(file), sha256=runtime.file_hash(file), **metadata)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        # If start/stop is uncertain, preserve ownership and forbid automatic replay.
        if started and not video.get('stop_confirmed'):
            record['recording_uncertain'] = True
        reason = str(exc)
        if owned_pid and 'empty media (0 bytes)' in reason:
            try:
                logs = run(['shell', 'hilog', '-x', '-P', owned_pid], cleanup=True)
                errors = [line.strip() for line in logs.splitlines()
                          if 'AVRecorder Prepare failed' in line or 'Screen capture failed' in line]
                if errors:
                    video['recorder_error'] = errors[-1][-500:]
                    reason += '; system log: ' + video['recorder_error']
            except (ValueError, OSError, subprocess.SubprocessError):
                pass
        video.update(status='in_doubt' if record.get('recording_uncertain') else 'failed', reason=reason)
    finally:
        if owned_pid and not stop_sent and not video.get('stop_confirmed'):
            try:
                stop()
                record.pop('recording_uncertain', None)
            except (ValueError, OSError, subprocess.SubprocessError) as exc:
                video.update(status='in_doubt', reason=str(exc))
                record['recording_uncertain'] = True
        save()


def reconcile_expired_authorization(video, run):
    """Settle a vanished authorization session as failure, never toggle or claim video."""
    if video.get('status') != 'awaiting_authorization' or video.get('backend') != 'huawei_service':
        raise ValueError('Only an awaiting system recording authorization can expire')
    filename = video.get('display_name', '')
    if not re.fullmatch(r'harness-[a-f0-9]{32}\.mp4', filename):
        raise ValueError('Invalid original recording identity')
    for _ in range(2):
        if capture_pids(run(['shell', 'hidumper', '-s', 'PlayerDistributedService'])):
            raise ValueError('Screen capture still active; retain the unresolved recording')
        if run(['shell', 'pidof', RECORDER]).strip():
            raise ValueError('Recorder process still exists; authorization outcome remains uncertain')
        query = run(['shell', 'mediatool', 'query', filename, '-u'])
        if not re.fullmatch(r'\s*find 0 result\s*', query):
            raise ValueError('Recording output exists or media state is unknown; inspect original output')
    return {**video, 'status': 'not_recorded', 'authorization_expired': True,
            'reason': 'Recorder exited with no active capture and no matching media; no video was recorded'}


def recover_video(runtime, original, output, run):
    """Read-only recovery after a recorded stop request; never replay a toggle."""
    video = original.get('video', {})
    if not (video.get('stop_requested') or video.get('stop_confirmed')) or video.get('backend') != 'huawei_service':
        raise ValueError('Only a stopped or previously dispatched system recording can be recovered')
    if capture_pids(run(['shell', 'hidumper', '-s', 'PlayerDistributedService'])):
        raise ValueError('Screen capture still active; do not repeat start/stop')
    filename = video.get('display_name', '')
    if not re.fullmatch(r'harness-[a-f0-9]{32}\.mp4', filename):
        raise ValueError('Invalid original recording identity')
    query = run(['shell', 'mediatool', 'query', filename, '-u'])
    matches = re.findall(r'file://media/Photo/[A-Za-z0-9_./-]+', query)
    if len(matches) != 1 or not matches[0].endswith('/' + filename):
        raise ValueError('Original recording not uniquely available')
    remote = '/data/local/tmp/' + filename
    file = Path(output) / 'recording-recovered.mp4'
    export_backend = export_media(run, filename, matches[0], remote, file)
    metadata = mp4_metadata(file)
    if metadata['duration_seconds'] < video['requested_seconds'] * .8:
        raise ValueError('Recovered video shorter than requested observation')
    return {**{key: value for key, value in video.items() if key != 'reason'}, 'status': 'recorded', 'stop_confirmed': True, 'media_uri': matches[0],
            'path': str(file), 'sha256': runtime.file_hash(file), 'export_backend': export_backend, **metadata}


def mp4_metadata(path):
    """Read bounded container metadata without loading the video payload into memory."""
    size = Path(path).stat().st_size
    duration, video, media, brand = 0, False, False, False
    with Path(path).open('rb') as stream:
        def boxes(start, end):
            offset, count = start, 0
            while offset < end:
                count += 1
                if count > 10000 or end - offset < 8:
                    raise ValueError('Invalid MP4 box table')
                stream.seek(offset)
                length, kind = struct.unpack('>I4s', stream.read(8))
                header = 8
                if length == 1:
                    if end - offset < 16:
                        raise ValueError('Truncated MP4 extended box')
                    length = struct.unpack('>Q', stream.read(8))[0]
                    header = 16
                elif length == 0:
                    length = end - offset
                if length < header or offset + length > end:
                    raise ValueError('Truncated MP4 box')
                yield kind, offset + header, offset + length
                offset += length

        for kind, begin, end in boxes(0, size):
            brand |= kind == b'ftyp' and end - begin >= 8
            media |= kind == b'mdat' and end > begin
            if kind != b'moov':
                continue
            for child, left, right in boxes(begin, end):
                if child == b'mvhd':
                    stream.seek(left)
                    data = stream.read(min(right - left, 32))
                    if len(data) >= 20 and data[0] == 0:
                        scale, ticks = struct.unpack('>II', data[12:20])
                    elif len(data) >= 32 and data[0] == 1:
                        scale, ticks = struct.unpack('>IQ', data[20:32])
                    else:
                        raise ValueError('Invalid MP4 movie duration')
                    duration = ticks / scale if scale else 0
                if child == b'trak':
                    for track, a, b in boxes(left, right):
                        if track != b'mdia':
                            continue
                        for handler, c, d in boxes(a, b):
                            if handler == b'hdlr' and d - c >= 12:
                                stream.seek(c + 8)
                                video |= stream.read(4) == b'vide'
    if not brand or not media or not video or not 0 < duration < 3600:
        raise ValueError('Recorder did not produce a finalized MP4 video with duration')
    return {'duration_seconds': duration, 'size_bytes': size}
