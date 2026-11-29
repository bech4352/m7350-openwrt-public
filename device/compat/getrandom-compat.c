// SPDX-License-Identifier: GPL-2.0-only
/*
 * getrandom() compatibility for old kernels, loaded with LD_PRELOAD.
 *
 * ubusd in OpenWrt 25.12 (ubus 24864e7, "ubusd_id: use GRND_INSECURE to
 * avoid blocking boot on getrandom()") calls getrandom(..., GRND_INSECURE).
 * GRND_INSECURE exists since Linux 5.6; the M7350's vendor kernel is 3.18
 * and returns EINVAL, so ubusd cannot allocate client IDs and procd never
 * gets past "- ubus -".
 *
 * GRND_INSECURE means "random bytes, never block". On kernels that reject
 * it, ask for the same without the flag and with GRND_NONBLOCK, and fall
 * back to /dev/urandom (never blocks) if the pool is not ready yet. Calls
 * without GRND_INSECURE are passed to the kernel unchanged.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <sys/syscall.h>
#include <sys/types.h>
#include <unistd.h>

#ifndef GRND_NONBLOCK
#define GRND_NONBLOCK 0x0001
#endif
#ifndef GRND_INSECURE
#define GRND_INSECURE 0x0004
#endif

#ifdef GETRANDOM_COMPAT_TEST
/* tests: simulate a kernel older than 5.6 */
static long sys_getrandom(void *buf, size_t len, unsigned int flags)
{
	if (flags & GRND_INSECURE) {
		errno = EINVAL;
		return -1;
	}
	if (getenv("GETRANDOM_COMPAT_TEST_EAGAIN") && (flags & GRND_NONBLOCK)) {
		errno = EAGAIN;
		return -1;
	}
	return syscall(SYS_getrandom, buf, len, flags);
}
#else
static long sys_getrandom(void *buf, size_t len, unsigned int flags)
{
	return syscall(SYS_getrandom, buf, len, flags);
}
#endif

static ssize_t read_urandom(void *buf, size_t len)
{
	size_t done = 0;
	int fd = open("/dev/urandom", O_RDONLY | O_CLOEXEC);

	if (fd < 0)
		return -1;
	while (done < len) {
		ssize_t n = read(fd, (char *)buf + done, len - done);
		if (n < 0 && errno == EINTR)
			continue;
		if (n <= 0)
			break;
		done += n;
	}
	close(fd);
	return done ? (ssize_t)done : -1;
}

ssize_t getrandom(void *buf, size_t len, unsigned int flags)
{
	long r = sys_getrandom(buf, len, flags);
	int saved;

	if (r >= 0 || !(flags & GRND_INSECURE) || errno != EINVAL)
		return r;

	r = sys_getrandom(buf, len, (flags & ~GRND_INSECURE) | GRND_NONBLOCK);
	if (r >= 0)
		return r;
	saved = errno;
	if (saved == EAGAIN || saved == ENOSYS || saved == EINVAL)
		return read_urandom(buf, len);
	errno = saved;
	return -1;
}
