# Source before changing a deployment. Child scripts reuse the parent's lock.
lock_deploy() {
    local lock=/run/lock/nexus-compose-start.lock
    if ! [ "/proc/$$/fd/9" -ef "$lock" ]; then
        exec 9>> "$lock"
    fi
    flock -x 9
}
